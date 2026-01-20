# Embedding 배치 처리 및 최적화

## 개요

이 문서는 WeKnora 시스템에서 Embedding을 효율적으로 생성하고 저장하기 위한 배치 처리 메커니즘을 상세히 설명합니다.

---

## 1. 배치 처리 개요

### 1.1 배치 처리의 필요성

1. **성능 향상**: 여러 텍스트를 한 번에 처리하여 네트워크 오버헤드 감소
2. **비용 절감**: API 호출 횟수 감소
3. **처리량 증가**: 병렬 처리로 전체 처리 시간 단축

### 1.2 배치 처리 단계

```
[IndexInfo 리스트] (예: 100개)
    ↓
[텍스트 추출] (100개 텍스트)
    ↓
[배치 분할] (20개 배치, 각 5개)
    ↓
[고루틴 풀 제출] (20개 작업)
    ↓
[병렬 처리] (최대 5개 동시 실행)
    ↓
[결과 수집] (100개 벡터)
    ↓
[배치 저장] (3개 배치, 각 40개)
    ↓
[동시 저장] (3개 배치 동시 저장)
```

---

## 2. BatchEmbedWithPool - 고루틴 풀 기반 배치 처리

### 2.1 개요

**위치**: `internal/models/embedding/batch.go` (라인 26-95)

`BatchEmbedWithPool`은 고루틴 풀을 사용하여 여러 배치를 병렬로 처리합니다.

### 2.2 구조체

```go
type batchEmbedder struct {
    pool *ants.Pool  // 고루틴 풀
}

type textEmbedding struct {
    text    string
    results []float32
}
```

### 2.3 구현 상세

```go
func (e *batchEmbedder) BatchEmbedWithPool(ctx context.Context, 
    model Embedder, texts []string,
) ([][]float32, error) {
    // 1. 동기화 변수
    var wg sync.WaitGroup
    var mu sync.Mutex
    var firstErr error
    
    // 2. 배치 크기 설정
    batchSizeStr := os.Getenv("BATCH_EMBED_SIZE")
    if batchSizeStr == "" {
        batchSizeStr = "5"  // 기본값: 5
    }
    batchSize, _ := strconv.Atoi(batchSizeStr)
    
    // 3. 텍스트를 textEmbedding 객체로 변환
    textEmbeddings := utils.MapSlice(texts, func(text string) *textEmbedding {
        return &textEmbedding{text: text}
    })
    
    // 4. 배치 처리 함수 정의
    processChunk := func(texts []*textEmbedding) func() {
        return func() {
            defer wg.Done()
            
            // 에러가 이미 발생한 경우 스킵
            if firstErr != nil {
                return
            }
            
            // 텍스트 리스트 추출
            textList := utils.MapSlice(texts, func(text *textEmbedding) string {
                return text.text
            })
            
            // Embedding 생성
            embedding, err := model.BatchEmbed(ctx, textList)
            if err != nil {
                mu.Lock()
                if firstErr == nil {
                    firstErr = err
                }
                mu.Unlock()
                return
            }
            
            // 결과 저장
            mu.Lock()
            for i, text := range texts {
                if text == nil {
                    continue
                }
                text.results = embedding[i]
            }
            mu.Unlock()
        }
    }
    
    // 5. 모든 배치를 고루틴 풀에 제출
    for _, texts := range utils.ChunkSlice(textEmbeddings, batchSize) {
        wg.Add(1)
        err := e.pool.Submit(processChunk(texts))
        if err != nil {
            return nil, err
        }
    }
    
    // 6. 모든 작업 완료 대기
    wg.Wait()
    
    // 7. 에러 확인
    if firstErr != nil {
        return nil, firstErr
    }
    
    // 8. 결과 수집 및 반환
    results := utils.MapSlice(textEmbeddings, func(text *textEmbedding) []float32 {
        return text.results
    })
    return results, nil
}
```

### 2.4 주요 특징

1. **고루틴 풀**: `ants` 라이브러리를 사용한 고루틴 풀
2. **배치 크기**: 환경변수 `BATCH_EMBED_SIZE`로 조정 가능 (기본값: 5)
3. **병렬 처리**: 여러 배치를 동시에 처리
4. **에러 처리**: 첫 번째 에러를 기록하고 모든 작업 완료 후 반환
5. **동기화**: `sync.Mutex`로 결과 저장 동기화

---

## 3. KeywordsVectorHybridRetrieveEngine의 배치 저장

### 3.1 BatchIndex() - 메인 배치 처리

**위치**: `internal/application/service/retriever/keywords_vector_hybrid_indexer.go` (라인 63-112)

```go
func (v *KeywordsVectorHybridRetrieveEngineService) BatchIndex(ctx context.Context,
    embedder embedding.Embedder, indexInfoList []*types.IndexInfo, 
    retrieverTypes []types.RetrieverType,
) error {
    if len(indexInfoList) == 0 {
        return nil
    }
    
    // 벡터 검색이 활성화된 경우
    if slices.Contains(retrieverTypes, types.VectorRetrieverType) {
        // 1. 텍스트 리스트 추출
        var contentList []string
        for _, indexInfo := range indexInfoList {
            contentList = append(contentList, indexInfo.Content)
        }
        
        // 2. Embedding 생성 (최대 5회 재시도)
        var embeddings [][]float32
        var err error
        for range 5 {
            embeddings, err = embedder.BatchEmbedWithPool(ctx, embedder, contentList)
            if err == nil {
                break
            }
            logger.Errorf(ctx, "BatchEmbedWithPool failed: %v", err)
            time.Sleep(100 * time.Millisecond)
        }
        if err != nil {
            return err
        }
        
        // 3. 배치 분할 (배치 크기: 40)
        batchSize := 40
        chunks := utils.ChunkSlice(indexInfoList, batchSize)
        
        // 4. 동시성 제어
        const maxConcurrency = 5
        if len(chunks) <= maxConcurrency {
            // 작은 배치 수: 단순 동시 실행
            return v.concurrentBatchSave(ctx, chunks, embeddings, batchSize)
        }
        
        // 큰 배치 수: 제한된 동시성으로 실행
        return v.boundedConcurrentBatchSave(ctx, chunks, embeddings, batchSize, maxConcurrency)
    }
    
    // 키워드 검색만 사용하는 경우
    chunks := utils.ChunkSlice(indexInfoList, 10)
    const maxConcurrency = 5
    if len(chunks) <= maxConcurrency {
        return v.concurrentBatchSaveNoEmbedding(ctx, chunks)
    }
    return v.boundedConcurrentBatchSaveNoEmbedding(ctx, chunks, maxConcurrency)
}
```

### 3.2 concurrentBatchSave() - 단순 동시 저장

**위치**: `internal/application/service/retriever/keywords_vector_hybrid_indexer.go` (라인 114-134)

```go
func (v *KeywordsVectorHybridRetrieveEngineService) concurrentBatchSave(
    ctx context.Context,
    chunks [][]*types.IndexInfo,
    embeddings [][]float32,
    batchSize int,
) error {
    g, ctx := errgroup.WithContext(ctx)
    
    for i, indexChunk := range chunks {
        g.Go(func() error {
            // Embedding 맵 생성
            params := make(map[string]any)
            embeddingMap := make(map[string][]float32)
            for j, indexInfo := range indexChunk {
                embeddingMap[indexInfo.SourceID] = embeddings[i*batchSize+j]
            }
            params["embedding"] = embeddingMap
            
            // 배치 저장
            return v.indexRepository.BatchSave(ctx, indexChunk, params)
        })
    }
    
    return g.Wait()
}
```

**특징**:
- **errgroup 사용**: 모든 고루틴의 에러를 수집
- **동시 실행**: 모든 배치를 동시에 저장
- **에러 전파**: 하나라도 실패하면 전체 실패

### 3.3 boundedConcurrentBatchSave() - 제한된 동시 저장

**위치**: `internal/application/service/retriever/keywords_vector_hybrid_indexer.go` (라인 136-166)

```go
func (v *KeywordsVectorHybridRetrieveEngineService) boundedConcurrentBatchSave(
    ctx context.Context,
    chunks [][]*types.IndexInfo,
    embeddings [][]float32,
    batchSize int,
    maxConcurrency int,
) error {
    g, ctx := errgroup.WithContext(ctx)
    sem := make(chan struct{}, maxConcurrency)  // Semaphore
    
    for i, indexChunk := range chunks {
        g.Go(func() error {
            // Semaphore 획득
            select {
            case sem <- struct{}{}:
                defer func() { <-sem }()  // 해제
            case <-ctx.Done():
                return ctx.Err()
            }
            
            // Embedding 맵 생성
            params := make(map[string]any)
            embeddingMap := make(map[string][]float32)
            for j, indexInfo := range indexChunk {
                embeddingMap[indexInfo.SourceID] = embeddings[i*batchSize+j]
            }
            params["embedding"] = embeddingMap
            
            // 배치 저장
            return v.indexRepository.BatchSave(ctx, indexChunk, params)
        })
    }
    
    return g.Wait()
}
```

**특징**:
- **Semaphore 패턴**: 최대 동시 실행 수 제한
- **리소스 관리**: 데이터베이스 부하 방지
- **확장성**: 큰 배치 수에도 안정적 처리

---

## 4. 배치 크기 설정

### 4.1 Embedding 생성 배치 크기

| 파라미터 | 환경변수 | 기본값 | 설명 |
|---------|---------|-------|------|
| `BATCH_EMBED_SIZE` | `BATCH_EMBED_SIZE` | 5 | 고루틴 풀에서 처리할 배치 크기 |

**설정 방법**:
```bash
export BATCH_EMBED_SIZE=10
```

**고려사항**:
- **API 제한**: 각 Embedder의 API 제한 확인
- **메모리**: 배치 크기가 클수록 메모리 사용량 증가
- **성능**: 적절한 배치 크기로 처리량 최적화

### 4.2 저장 배치 크기

| 파라미터 | 값 | 설명 |
|---------|-----|------|
| `batchSize` (벡터) | 40 | 벡터 검색 사용 시 배치 크기 |
| `batchSize` (키워드) | 10 | 키워드 검색만 사용 시 배치 크기 |

**설정 위치**: `keywords_vector_hybrid_indexer.go` (라인 90, 106)

---

## 5. 동시성 제어

### 5.1 Embedding 생성 동시성

- **고루틴 풀 크기**: `ants.Pool`의 크기로 제어
- **배치 크기**: `BATCH_EMBED_SIZE`로 조정
- **자동 조정**: 풀 크기에 따라 자동으로 동시 실행 수 제한

### 5.2 저장 동시성

| 배치 수 | 동시성 제어 방식 |
|---------|----------------|
| ≤ 5 | `concurrentBatchSave()` - 제한 없음 |
| > 5 | `boundedConcurrentBatchSave()` - 최대 5개 동시 실행 |

### 5.3 Semaphore 패턴

```go
sem := make(chan struct{}, maxConcurrency)  // 버퍼 크기 = 최대 동시 실행 수

// 획득
sem <- struct{}{}

// 해제
<-sem
```

**장점**:
- **리소스 제어**: 데이터베이스 연결 수 제한
- **안정성**: 과부하 방지
- **예측 가능성**: 최대 동시 실행 수 보장

---

## 6. 에러 처리 및 재시도

### 6.1 Embedding 생성 재시도

```go
var embeddings [][]float32
var err error
for range 5 {  // 최대 5회 재시도
    embeddings, err = embedder.BatchEmbedWithPool(ctx, embedder, contentList)
    if err == nil {
        break
    }
    logger.Errorf(ctx, "BatchEmbedWithPool failed: %v", err)
    time.Sleep(100 * time.Millisecond)  // 100ms 대기
}
```

**재시도 전략**:
- **최대 횟수**: 5회
- **대기 시간**: 100ms (고정)
- **조건**: 에러 발생 시에만 재시도

### 6.2 저장 에러 처리

- **errgroup**: 모든 고루틴의 에러 수집
- **에러 전파**: 하나라도 실패하면 전체 실패
- **롤백**: 실패 시 이전 작업 롤백

---

## 7. 성능 최적화 전략

### 7.1 배치 크기 최적화

1. **API 제한 확인**: 각 Embedder의 최대 배치 크기 확인
2. **메모리 고려**: 시스템 메모리에 맞게 조정
3. **처리량 측정**: 다양한 배치 크기로 성능 테스트

### 7.2 동시성 최적화

1. **데이터베이스 연결**: 연결 풀 크기 고려
2. **CPU 코어 수**: CPU 코어 수에 맞게 조정
3. **네트워크 대역폭**: 네트워크 용량 고려

### 7.3 메모리 최적화

1. **스트리밍 처리**: 큰 리스트를 작은 배치로 분할
2. **결과 즉시 저장**: 메모리에 모든 결과를 보관하지 않음
3. **가비지 컬렉션**: 적절한 시점에 GC 유도

---

## 8. 처리 흐름 예시

### 8.1 예시: 100개 Chunk 처리

```
1. IndexInfo 리스트: 100개
    ↓
2. 텍스트 추출: 100개
    ↓
3. Embedding 생성:
   - 배치 분할: 20개 배치 (각 5개)
   - 고루틴 풀 제출: 20개 작업
   - 병렬 처리: 풀 크기에 따라 동시 실행
   - 결과 수집: 100개 벡터
    ↓
4. 배치 저장:
   - 배치 분할: 3개 배치 (40, 40, 20)
   - 동시 저장: 3개 배치 동시 저장 (≤ 5이므로 제한 없음)
   - 완료: 100개 인덱스 저장 완료
```

### 8.2 예시: 500개 Chunk 처리

```
1. IndexInfo 리스트: 500개
    ↓
2. 텍스트 추출: 500개
    ↓
3. Embedding 생성:
   - 배치 분할: 100개 배치 (각 5개)
   - 고루틴 풀 제출: 100개 작업
   - 병렬 처리: 풀 크기에 따라 동시 실행
   - 결과 수집: 500개 벡터
    ↓
4. 배치 저장:
   - 배치 분할: 13개 배치 (각 40개, 마지막 20개)
   - 동시 저장: Semaphore로 최대 5개 동시 실행
   - 완료: 500개 인덱스 저장 완료
```

---

## 9. 모니터링 및 디버깅

### 9.1 로깅

```go
logger.Infof(ctx, "[Postgres] Batch saving %d indices", len(indexInfoList))
logger.Infof(ctx, "[Postgres] Successfully batch saved %d indices", len(indexInfoList))
```

### 9.2 성능 메트릭

- **처리 시간**: 각 단계별 소요 시간
- **배치 수**: 처리된 배치 수
- **에러율**: 실패한 배치 비율

### 9.3 디버깅 팁

1. **배치 크기 조정**: 작은 배치로 시작하여 점진적 증가
2. **동시성 제한**: 동시 실행 수를 낮춰서 안정성 확인
3. **에러 로그**: 상세한 에러 로그로 문제 진단

---

## 10. 참고 자료

- Embedding 파이프라인 개요: `docs/embedding_pipeline_overview.md`
- Embedder 구현체: `docs/embedding_embedder_implementations.md`
- 벡터 DB 저장: `docs/embedding_vector_storage.md`
- batchEmbedder: `internal/models/embedding/batch.go`
- KeywordsVectorHybridRetrieveEngine: `internal/application/service/retriever/keywords_vector_hybrid_indexer.go`
