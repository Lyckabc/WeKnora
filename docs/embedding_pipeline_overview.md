# Embedding 파이프라인 개요

## 개요

이 문서는 WeKnora 시스템에서 Chunk를 벡터로 변환하고 벡터 데이터베이스에 저장하는 Embedding 파이프라인의 전체 흐름을 설명합니다.

---

## 1. 전체 파이프라인 흐름도

```
[processChunks] IndexInfo 리스트 생성
    ↓
[CompositeRetrieveEngine] BatchIndex() 호출
    ↓
[KeywordsVectorHybridRetrieveEngine] BatchIndex()
    ├── Embedding 생성 필요 여부 확인
    ├── [batchEmbedder] BatchEmbedWithPool()
    │   ├── 텍스트를 배치로 분할
    │   ├── 고루틴 풀에 제출
    │   └── 각 Embedder 구현체의 BatchEmbed() 호출
    │       ├── OpenAIEmbedder
    │       ├── OllamaEmbedder
    │       ├── JinaEmbedder
    │       ├── AliyunEmbedder
    │       └── VolcengineEmbedder
    └── 배치 저장
        ├── [Postgres Repository] BatchSave()
        ├── [Qdrant Repository] BatchSave()
        └── [Elasticsearch Repository] BatchSave()
```

---

## 2. 주요 컴포넌트

### 2.1 서비스 레이어

| 컴포넌트 | 위치 | 역할 |
|---------|------|------|
| `CompositeRetrieveEngine` | `internal/application/service/retriever/composite.go` | 여러 검색 엔진을 통합 관리 |
| `KeywordsVectorHybridRetrieveEngineService` | `internal/application/service/retriever/keywords_vector_hybrid_indexer.go` | 키워드+벡터 하이브리드 검색 엔진 |

### 2.2 Embedder 레이어

| 컴포넌트 | 위치 | 역할 |
|---------|------|------|
| `Embedder` 인터페이스 | `internal/models/embedding/embedder.go` | 텍스트를 벡터로 변환하는 인터페이스 |
| `batchEmbedder` | `internal/models/embedding/batch.go` | 고루틴 풀을 사용한 배치 임베딩 처리 |

### 2.3 저장소 레이어

| 컴포넌트 | 위치 | 역할 |
|---------|------|------|
| `Postgres Repository` | `internal/application/repository/retriever/postgres/` | PostgreSQL + pgvector 저장 |
| `Qdrant Repository` | `internal/application/repository/retriever/qdrant/` | Qdrant 벡터 DB 저장 |
| `Elasticsearch Repository` | `internal/application/repository/retriever/elasticsearch/` | Elasticsearch 저장 |

---

## 3. 단계별 상세 흐름

### 3.1 단계 1: IndexInfo 생성

**위치**: `internal/application/service/knowledge.go` (라인 1281-1293)

```go
indexInfoList := make([]*types.IndexInfo, 0, len(insertChunks))
for _, chunk := range insertChunks {
    indexInfoList = append(indexInfoList, &types.IndexInfo{
        Content:         chunk.Content,
        SourceID:        chunk.ID,
        SourceType:      types.ChunkSourceType,
        ChunkID:         chunk.ID,
        KnowledgeID:     knowledge.ID,
        KnowledgeBaseID: knowledge.KnowledgeBaseID,
    })
}
```

**IndexInfo 구조**:
- `Content`: 임베딩을 생성할 텍스트
- `SourceID`: Chunk ID
- `ChunkID`: Chunk ID
- `KnowledgeID`: Knowledge ID
- `KnowledgeBaseID`: Knowledge Base ID

### 3.2 단계 2: CompositeRetrieveEngine.BatchIndex()

**위치**: `internal/application/service/retriever/composite.go` (라인 220-246)

```go
func (c *CompositeRetrieveEngine) BatchIndex(ctx context.Context,
    embedder embedding.Embedder, indexInfoList []*types.IndexInfo,
) error {
    // 1. 중복 제거
    indexInfoList = common.Deduplicate(
        func(info *types.IndexInfo) string { return info.SourceID }, 
        indexInfoList...,
    )
    
    // 2. 등록된 모든 검색 엔진에 대해 동시 실행
    err := c.concurrentExecWithError(ctx, func(ctx context.Context, engineInfo *engineInfo) error {
        return engineInfo.retrieveEngine.BatchIndex(
            ctx,
            embedder,
            indexInfoList,
            engineInfo.retrieverType,
        )
    })
    
    return err
}
```

**특징**:
- 중복 제거: 동일한 `SourceID`를 가진 항목 제거
- 동시 실행: 여러 검색 엔진에 동시에 인덱싱

### 3.3 단계 3: KeywordsVectorHybridRetrieveEngine.BatchIndex()

**위치**: `internal/application/service/retriever/keywords_vector_hybrid_indexer.go` (라인 63-112)

#### 3.3.1 Embedding 생성

```go
func (v *KeywordsVectorHybridRetrieveEngineService) BatchIndex(ctx context.Context,
    embedder embedding.Embedder, indexInfoList []*types.IndexInfo, 
    retrieverTypes []types.RetrieverType,
) error {
    // 1. 벡터 검색이 활성화된 경우에만 Embedding 생성
    if slices.Contains(retrieverTypes, types.VectorRetrieverType) {
        // 2. 텍스트 리스트 추출
        var contentList []string
        for _, indexInfo := range indexInfoList {
            contentList = append(contentList, indexInfo.Content)
        }
        
        // 3. Embedding 생성 (최대 5회 재시도)
        var embeddings [][]float32
        var err error
        for range 5 {
            embeddings, err = embedder.BatchEmbedWithPool(ctx, embedder, contentList)
            if err == nil {
                break
            }
            time.Sleep(100 * time.Millisecond)
        }
        
        // 4. 배치 저장
        batchSize := 40
        chunks := utils.ChunkSlice(indexInfoList, batchSize)
        
        // 5. 동시성 제어
        const maxConcurrency = 5
        if len(chunks) <= maxConcurrency {
            return v.concurrentBatchSave(ctx, chunks, embeddings, batchSize)
        }
        return v.boundedConcurrentBatchSave(ctx, chunks, embeddings, batchSize, maxConcurrency)
    }
    
    // 키워드 검색만 사용하는 경우
    chunks := utils.ChunkSlice(indexInfoList, 10)
    // ...
}
```

**주요 처리**:
1. **텍스트 추출**: IndexInfo에서 Content 추출
2. **Embedding 생성**: `BatchEmbedWithPool()` 호출
3. **재시도 로직**: 최대 5회 재시도 (100ms 간격)
4. **배치 분할**: 40개씩 배치로 분할
5. **동시 저장**: 최대 5개 배치 동시 저장

### 3.4 단계 4: batchEmbedder.BatchEmbedWithPool()

**위치**: `internal/models/embedding/batch.go` (라인 26-95)

```go
func (e *batchEmbedder) BatchEmbedWithPool(ctx context.Context, 
    model Embedder, texts []string,
) ([][]float32, error) {
    // 1. 배치 크기 설정 (환경변수 또는 기본값 5)
    batchSize := getBatchSize() // 기본값: 5
    
    // 2. 텍스트를 textEmbedding 객체로 변환
    textEmbeddings := utils.MapSlice(texts, func(text string) *textEmbedding {
        return &textEmbedding{text: text}
    })
    
    // 3. 각 배치를 고루틴 풀에 제출
    for _, texts := range utils.ChunkSlice(textEmbeddings, batchSize) {
        wg.Add(1)
        e.pool.Submit(processChunk(texts))
    }
    
    // 4. 모든 작업 완료 대기
    wg.Wait()
    
    // 5. 결과 수집 및 반환
    results := utils.MapSlice(textEmbeddings, func(text *textEmbedding) []float32 {
        return text.results
    })
    return results, nil
}
```

**특징**:
- **고루틴 풀 사용**: `ants` 라이브러리를 사용한 고루틴 풀
- **배치 크기**: 환경변수 `BATCH_EMBED_SIZE` (기본값: 5)
- **병렬 처리**: 여러 배치를 동시에 처리

### 3.5 단계 5: Embedder 구현체의 BatchEmbed()

각 Embedder 구현체는 `BatchEmbed()` 메서드를 구현합니다:

- **OpenAIEmbedder**: OpenAI API 호출
- **OllamaEmbedder**: 로컬 Ollama 서비스 호출
- **JinaEmbedder**: Jina AI API 호출
- **AliyunEmbedder**: Aliyun DashScope API 호출
- **VolcengineEmbedder**: Volcengine Ark API 호출

자세한 내용은 `embedding_embedder_implementations.md` 참조.

### 3.6 단계 6: 벡터 DB 저장

#### 3.6.1 Postgres 저장

**위치**: `internal/application/repository/retriever/postgres/repository.go`

```go
func (g *pgRepository) BatchSave(
    ctx context.Context, indexInfoList []*types.IndexInfo, 
    additionalParams map[string]any,
) error {
    // IndexInfo를 pgVector로 변환
    indexInfoDBList := make([]*pgVector, len(indexInfoList))
    for i := range indexInfoList {
        indexInfoDBList[i] = toDBVectorEmbedding(indexInfoList[i], additionalParams)
    }
    
    // 배치 INSERT (중복 시 무시)
    err := g.db.WithContext(ctx).Clauses(
        clause.OnConflict{DoNothing: true},
    ).Create(indexInfoDBList).Error
    
    return err
}
```

#### 3.6.2 Qdrant 저장

**위치**: `internal/application/repository/retriever/qdrant/repository.go`

```go
func (q *qdrantRepository) BatchSave(ctx context.Context,
    embeddingList []*types.IndexInfo, additionalParams map[string]any,
) error {
    // 차원별로 그룹화
    pointsByDimension := make(map[int][]*qdrant.PointStruct)
    
    for _, embedding := range embeddingList {
        dimension := len(embeddingDB.Embedding)
        point := &qdrant.PointStruct{
            Id:      qdrant.NewID(uuid.New().String()),
            Vectors: qdrant.NewVectors(embeddingDB.Embedding...),
            Payload: createPayload(embeddingDB),
        }
        pointsByDimension[dimension] = append(pointsByDimension[dimension], point)
    }
    
    // 각 차원별 컬렉션에 저장
    for dimension, points := range pointsByDimension {
        collectionName := q.getCollectionName(dimension)
        q.client.Upsert(ctx, &qdrant.UpsertPoints{
            CollectionName: collectionName,
            Points:         points,
        })
    }
}
```

#### 3.6.3 Elasticsearch 저장

**위치**: `internal/application/repository/retriever/elasticsearch/`

Elasticsearch는 벡터와 키워드 검색을 모두 지원하는 하이브리드 저장소입니다.

---

## 4. 주요 설정 파라미터

### 4.1 Embedding 설정

| 파라미터 | 기본값 | 설명 |
|---------|-------|------|
| `BATCH_EMBED_SIZE` | 5 | 고루틴 풀에서 처리할 배치 크기 |
| `batchSize` (저장) | 40 | 벡터 DB 저장 시 배치 크기 |
| `maxConcurrency` | 5 | 최대 동시 저장 배치 수 |

### 4.2 재시도 설정

| 파라미터 | 값 | 설명 |
|---------|-----|------|
| `maxRetries` (Embedding) | 5 | Embedding 생성 최대 재시도 횟수 |
| `retryInterval` | 100ms | 재시도 간격 |

---

## 5. 에러 처리

### 5.1 Embedding 생성 실패

- **재시도**: 최대 5회 재시도 (100ms 간격)
- **실패 시**: Chunk 및 인덱스 데이터 정리 후 상태 업데이트

### 5.2 저장 실패

- **롤백**: Chunk 삭제 및 인덱스 삭제
- **상태 업데이트**: `ParseStatus = "failed"`

---

## 6. 성능 최적화

### 6.1 병렬 처리

1. **고루틴 풀**: Embedding 생성을 병렬로 처리
2. **동시 저장**: 여러 배치를 동시에 저장
3. **Semaphore**: 동시성 제어로 리소스 관리

### 6.2 배치 처리

1. **배치 크기 조정**: 환경변수로 조정 가능
2. **배치 분할**: 큰 리스트를 작은 배치로 분할
3. **중복 제거**: 동일한 SourceID 제거

---

## 7. 데이터 흐름 예시

### 7.1 예시: 100개 Chunk 처리

```
1. IndexInfo 생성: 100개
    ↓
2. 중복 제거: 100개 (중복 없음)
    ↓
3. Embedding 생성:
   - 텍스트 추출: 100개
   - 배치 분할: 20개 배치 (각 5개)
   - 고루틴 풀에 제출: 20개 작업
   - 병렬 처리: 최대 5개 동시 실행
   - 결과 수집: 100개 벡터
    ↓
4. 배치 저장:
   - 배치 분할: 3개 배치 (40, 40, 20)
   - 동시 저장: 3개 배치 동시 저장
   - 완료: 100개 인덱스 저장 완료
```

---

## 8. 참고 자료

- Embedder 구현체: `docs/embedding_embedder_implementations.md`
- 배치 처리: `docs/embedding_batch_processing.md`
- 벡터 DB 저장: `docs/embedding_vector_storage.md`
- CompositeRetrieveEngine: `internal/application/service/retriever/composite.go`
- KeywordsVectorHybridRetrieveEngine: `internal/application/service/retriever/keywords_vector_hybrid_indexer.go`
