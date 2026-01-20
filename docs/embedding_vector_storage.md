# 벡터 데이터베이스 저장

## 개요

이 문서는 WeKnora 시스템에서 Embedding 벡터를 다양한 벡터 데이터베이스에 저장하는 방식을 상세히 설명합니다.

---

## 1. 지원하는 벡터 데이터베이스

### 1.1 지원 데이터베이스

| 데이터베이스 | 위치 | 특징 |
|------------|------|------|
| **PostgreSQL + pgvector** | `internal/application/repository/retriever/postgres/` | PostgreSQL 확장, BM25 + 벡터 하이브리드 검색 |
| **Qdrant** | `internal/application/repository/retriever/qdrant/` | 전용 벡터 DB, HNSW 인덱스 |
| **Elasticsearch** | `internal/application/repository/retriever/elasticsearch/` | 검색 엔진, 키워드 + 벡터 하이브리드 |

---

## 2. PostgreSQL + pgvector

### 2.1 테이블 스키마

**위치**: `migrations/versioned/000002_embeddings.up.sql`

```sql
CREATE TABLE IF NOT EXISTS embeddings (
    id SERIAL PRIMARY KEY,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    
    source_id VARCHAR(64) NOT NULL,
    source_type INTEGER NOT NULL,
    chunk_id VARCHAR(64),
    knowledge_id VARCHAR(64),
    knowledge_base_id VARCHAR(64),
    content TEXT,
    dimension INTEGER NOT NULL,
    embedding halfvec  -- pgvector의 halfvec 타입
);

CREATE UNIQUE INDEX IF NOT EXISTS embeddings_unique_source 
    ON embeddings(source_id, source_type);

-- BM25 검색 인덱스 (ParadeDB)
CREATE INDEX embeddings_search_idx ON embeddings
USING bm25 (id, knowledge_base_id, content, knowledge_id, chunk_id)
WITH (
    key_field = 'id',
    text_fields = '{
        "content": {
          "tokenizer": {"type": "chinese_lindera"}
        }
    }'
);

-- HNSW 벡터 검색 인덱스 (차원별)
CREATE INDEX ON embeddings 
USING hnsw ((embedding::halfvec(3584)) halfvec_cosine_ops) 
WITH (m = 16, ef_construction = 64) 
WHERE (dimension = 3584);

CREATE INDEX ON embeddings 
USING hnsw ((embedding::halfvec(798)) halfvec_cosine_ops) 
WITH (m = 16, ef_construction = 64) 
WHERE (dimension = 798);
```

### 2.2 Go 구조체

**위치**: `internal/application/repository/retriever/postgres/structs.go`

```go
type pgVector struct {
    ID              uint                `gorm:"primarykey"`
    CreatedAt       time.Time           `gorm:"column:created_at"`
    UpdatedAt       time.Time           `gorm:"column:updated_at"`
    SourceID        string              `gorm:"column:source_id;not null"`
    SourceType      int                 `gorm:"column:source_type;not null"`
    ChunkID         string              `gorm:"column:chunk_id"`
    KnowledgeID     string              `gorm:"column:knowledge_id"`
    KnowledgeBaseID string              `gorm:"column:knowledge_base_id"`
    TagID           string              `gorm:"column:tag_id;index"`
    Content         string              `gorm:"column:content;not null"`
    Dimension       int                 `gorm:"column:dimension;not null"`
    Embedding       pgvector.HalfVector `gorm:"column:embedding;not null"`
    IsEnabled       bool                `gorm:"column:is_enabled;default:true;index"`
}
```

### 2.3 BatchSave() 구현

**위치**: `internal/application/repository/retriever/postgres/repository.go` (라인 92-108)

```go
func (g *pgRepository) BatchSave(
    ctx context.Context, indexInfoList []*types.IndexInfo, 
    additionalParams map[string]any,
) error {
    logger.Infof(ctx, "[Postgres] Batch saving %d indices", len(indexInfoList))
    
    // IndexInfo를 pgVector로 변환
    indexInfoDBList := make([]*pgVector, len(indexInfoList))
    for i := range indexInfoList {
        indexInfoDBList[i] = toDBVectorEmbedding(indexInfoList[i], additionalParams)
    }
    
    // 배치 INSERT (중복 시 무시)
    err := g.db.WithContext(ctx).Clauses(
        clause.OnConflict{DoNothing: true},
    ).Create(indexInfoDBList).Error
    
    if err != nil {
        logger.Errorf(ctx, "[Postgres] Batch save failed: %v", err)
        return err
    }
    
    logger.Infof(ctx, "[Postgres] Successfully batch saved %d indices", len(indexInfoList))
    return nil
}
```

### 2.4 toDBVectorEmbedding() - 변환 함수

```go
func toDBVectorEmbedding(indexInfo *types.IndexInfo, additionalParams map[string]any) *pgVector {
    pgVector := &pgVector{
        SourceID:        indexInfo.SourceID,
        SourceType:      int(indexInfo.SourceType),
        ChunkID:         indexInfo.ChunkID,
        KnowledgeID:     indexInfo.KnowledgeID,
        KnowledgeBaseID: indexInfo.KnowledgeBaseID,
        TagID:           indexInfo.TagID,
        Content:         indexInfo.Content,
        IsEnabled:       indexInfo.IsEnabled,
    }
    
    // Embedding 벡터 추출
    if embeddingMap, ok := additionalParams["embedding"].(map[string][]float32); ok {
        if embedding, ok := embeddingMap[indexInfo.SourceID]; ok {
            pgVector.Embedding = pgvector.NewHalfVector(embedding)
            pgVector.Dimension = len(embedding)
        }
    }
    
    return pgVector
}
```

### 2.5 특징

- **halfvec 타입**: 메모리 효율적인 반정밀도 벡터 저장
- **BM25 인덱스**: 키워드 검색 지원 (ParadeDB)
- **HNSW 인덱스**: 고속 벡터 유사도 검색
- **중복 방지**: `ON CONFLICT DO NOTHING`으로 중복 저장 방지

---

## 3. Qdrant

### 3.1 컬렉션 구조

Qdrant는 차원별로 별도의 컬렉션을 사용합니다.

**컬렉션 이름 형식**: `embeddings_{dimension}` (예: `embeddings_1536`)

### 3.2 Point 구조

**위치**: `internal/application/repository/retriever/qdrant/structs.go`

```go
type qdrantVectorEmbedding struct {
    SourceID        string
    SourceType      int
    ChunkID         string
    KnowledgeID     string
    KnowledgeBaseID string
    TagID           string
    Content         string
    Embedding       []float32
    IsEnabled       bool
}
```

### 3.3 BatchSave() 구현

**위치**: `internal/application/repository/retriever/qdrant/repository.go` (라인 206-265)

```go
func (q *qdrantRepository) BatchSave(ctx context.Context,
    embeddingList []*types.IndexInfo, additionalParams map[string]any,
) error {
    log := logger.GetLogger(ctx)
    if len(embeddingList) == 0 {
        return nil
    }
    
    log.Infof("[Qdrant] Batch saving %d indices", len(embeddingList))
    
    // 1. 차원별로 그룹화
    pointsByDimension := make(map[int][]*qdrant.PointStruct)
    
    for _, embedding := range embeddingList {
        embeddingDB := toQdrantVectorEmbedding(embedding, additionalParams)
        if len(embeddingDB.Embedding) == 0 {
            continue
        }
        
        dimension := len(embeddingDB.Embedding)
        
        // 2. Point 생성
        point := &qdrant.PointStruct{
            Id:      qdrant.NewID(uuid.New().String()),
            Vectors: qdrant.NewVectors(embeddingDB.Embedding...),
            Payload: createPayload(embeddingDB),
        }
        
        pointsByDimension[dimension] = append(
            pointsByDimension[dimension], 
            point,
        )
    }
    
    // 3. 각 차원별 컬렉션에 저장
    totalSaved := 0
    for dimension, points := range pointsByDimension {
        // 컬렉션 존재 확인 및 생성
        if err := q.ensureCollection(ctx, dimension); err != nil {
            return err
        }
        
        collectionName := q.getCollectionName(dimension)
        
        // Upsert 실행
        _, err := q.client.Upsert(ctx, &qdrant.UpsertPoints{
            CollectionName: collectionName,
            Points:         points,
        })
        
        if err != nil {
            log.Errorf("[Qdrant] Failed to batch save (dimension %d): %v", dimension, err)
            return err
        }
        
        totalSaved += len(points)
        log.Infof("[Qdrant] Saved %d points to collection %s", len(points), collectionName)
    }
    
    log.Infof("[Qdrant] Successfully batch saved %d indices", totalSaved)
    return nil
}
```

### 3.4 컬렉션 생성

```go
func (q *qdrantRepository) ensureCollection(ctx context.Context, dimension int) error {
    collectionName := q.getCollectionName(dimension)
    
    // 컬렉션 존재 확인
    collections, err := q.client.ListCollections(ctx)
    if err != nil {
        return err
    }
    
    exists := false
    for _, col := range collections {
        if col == collectionName {
            exists = true
            break
        }
    }
    
    if !exists {
        // 컬렉션 생성
        _, err := q.client.CreateCollection(ctx, &qdrant.CreateCollection{
            CollectionName: collectionName,
            VectorsConfig: &qdrant.VectorsConfig{
                Config: &qdrant.VectorsConfig_Params{
                    Params: &qdrant.VectorParams{
                        Size:     uint64(dimension),
                        Distance: qdrant.Distance_Cosine,
                    },
                },
            },
        })
        return err
    }
    
    return nil
}
```

### 3.5 Payload 생성

```go
func createPayload(embedding *qdrantVectorEmbedding) map[string]interface{} {
    return map[string]interface{}{
        "source_id":         embedding.SourceID,
        "source_type":       embedding.SourceType,
        "chunk_id":          embedding.ChunkID,
        "knowledge_id":       embedding.KnowledgeID,
        "knowledge_base_id": embedding.KnowledgeBaseID,
        "tag_id":            embedding.TagID,
        "content":           embedding.Content,
        "is_enabled":        embedding.IsEnabled,
    }
}
```

### 3.6 특징

- **차원별 컬렉션**: 각 벡터 차원마다 별도 컬렉션
- **자동 생성**: 컬렉션이 없으면 자동 생성
- **Upsert**: 기존 Point가 있으면 업데이트, 없으면 생성
- **HNSW 인덱스**: Qdrant의 기본 HNSW 인덱스 사용

---

## 4. Elasticsearch

### 4.1 인덱스 구조

**위치**: `internal/application/repository/retriever/elasticsearch/`

Elasticsearch는 벡터와 키워드 검색을 모두 지원하는 하이브리드 저장소입니다.

### 4.2 문서 구조

**위치**: `internal/application/repository/retriever/elasticsearch/structs.go`

```go
type VectorEmbedding struct {
    Content         string    `json:"content"`
    SourceID        string    `json:"source_id"`
    SourceType      int       `json:"source_type"`
    ChunkID         string    `json:"chunk_id"`
    KnowledgeID     string    `json:"knowledge_id"`
    KnowledgeBaseID string    `json:"knowledge_base_id"`
    Embedding       []float32 `json:"embedding"`
    IsEnabled       bool      `json:"is_enabled"`
}
```

### 4.3 BatchSave() 구현

**위치**: `internal/application/repository/retriever/elasticsearch/v8/repository.go`

```go
func (e *elasticsearchRepository) BatchSave(
    ctx context.Context, indexInfoList []*types.IndexInfo, 
    additionalParams map[string]any,
) error {
    // Bulk API를 사용한 배치 저장
    var bulkRequests []elastic.BulkableRequest
    
    for _, indexInfo := range indexInfoList {
        doc := ToDBVectorEmbedding(indexInfo, additionalParams)
        
        req := elastic.NewBulkIndexRequest().
            Index(e.indexName).
            Id(indexInfo.SourceID).
            Doc(doc)
        
        bulkRequests = append(bulkRequests, req)
    }
    
    // Bulk 실행
    bulkService := e.client.Bulk()
    for _, req := range bulkRequests {
        bulkService.Add(req)
    }
    
    _, err := bulkService.Do(ctx)
    return err
}
```

### 4.4 특징

- **Bulk API**: 여러 문서를 한 번에 저장
- **하이브리드 검색**: 키워드 + 벡터 검색 지원
- **인덱싱**: 자동 인덱싱 및 분석

---

## 5. 저장소 선택 기준

### 5.1 PostgreSQL + pgvector

**적합한 경우**:
- 이미 PostgreSQL을 사용 중인 경우
- BM25 + 벡터 하이브리드 검색이 필요한 경우
- 단일 데이터베이스로 통합 관리하고 싶은 경우

**장점**:
- 기존 인프라 활용
- 하이브리드 검색 지원
- 트랜잭션 지원

**단점**:
- 대규모 벡터 검색 성능 제한
- 인덱스 관리 복잡

### 5.2 Qdrant

**적합한 경우**:
- 대규모 벡터 검색이 필요한 경우
- 최고 성능이 필요한 경우
- 벡터 전용 데이터베이스가 필요한 경우

**장점**:
- 최적화된 벡터 검색 성능
- HNSW 인덱스
- 확장성

**단점**:
- 별도 인프라 필요
- 키워드 검색 지원 제한

### 5.3 Elasticsearch

**적합한 경우**:
- 키워드 검색이 중요한 경우
- 이미 Elasticsearch를 사용 중인 경우
- 복합 검색이 필요한 경우

**장점**:
- 강력한 키워드 검색
- 하이브리드 검색 지원
- 풍부한 검색 기능

**단점**:
- 벡터 검색 성능 제한
- 리소스 사용량 높음

---

## 6. 삭제 작업

### 6.1 PostgreSQL

```go
func (g *pgRepository) DeleteByKnowledgeIDList(
    ctx context.Context, knowledgeIDList []string, 
    dimension int, knowledgeType string,
) error {
    result := g.db.WithContext(ctx).
        Where("knowledge_id IN ?", knowledgeIDList).
        Delete(&pgVector{})
    return result.Error
}
```

### 6.2 Qdrant

```go
func (q *qdrantRepository) DeleteByKnowledgeIDList(
    ctx context.Context, knowledgeIDList []string, 
    dimension int, knowledgeType string,
) error {
    collectionName := q.getCollectionName(dimension)
    
    // Filter로 삭제
    _, err := q.client.Delete(ctx, &qdrant.DeletePoints{
        CollectionName: collectionName,
        Filter: &qdrant.Filter{
            Must: []*qdrant.Condition{
                {
                    Condition: &qdrant.Condition_Field{
                        Field: &qdrant.FieldCondition{
                            Key: "knowledge_id",
                            Match: &qdrant.Match{
                                Match: &qdrant.Match_Value{
                                    Value: &qdrant.Value{
                                        Kind: &qdrant.Value_StringValue{
                                            StringValue: knowledgeID,
                                        },
                                    },
                                },
                            },
                        },
                    },
                },
            },
        },
    })
    return err
}
```

### 6.3 Elasticsearch

```go
func (e *elasticsearchRepository) DeleteByKnowledgeIDList(
    ctx context.Context, knowledgeIDList []string, 
    dimension int, knowledgeType string,
) error {
    query := elastic.NewTermsQuery("knowledge_id", knowledgeIDList...)
    _, err := e.client.DeleteByQuery(e.indexName).
        Query(query).
        Do(ctx)
    return err
}
```

---

## 7. 검색 작업

### 7.1 벡터 검색

모든 저장소는 코사인 유사도를 사용한 벡터 검색을 지원합니다.

**PostgreSQL**:
```sql
SELECT *, 1 - (embedding <=> $1::halfvec) AS similarity
FROM embeddings
WHERE dimension = $2
ORDER BY embedding <=> $1::halfvec
LIMIT $3;
```

**Qdrant**:
```go
results, err := client.Search(ctx, &qdrant.SearchPoints{
    CollectionName: collectionName,
    Vector:         queryVector,
    Limit:          limit,
})
```

**Elasticsearch**:
```go
query := elastic.NewKnnQuery("embedding", queryVector, limit)
```

### 7.2 하이브리드 검색

PostgreSQL과 Elasticsearch는 키워드 + 벡터 하이브리드 검색을 지원합니다.

---

## 8. 성능 최적화

### 8.1 배치 크기

- **PostgreSQL**: 40개 배치
- **Qdrant**: 40개 배치
- **Elasticsearch**: 100개 배치 (Bulk API)

### 8.2 인덱스 최적화

- **HNSW 파라미터**: `m`, `ef_construction` 조정
- **인덱스 유지**: 정기적인 인덱스 재구성

### 8.3 연결 풀

- **PostgreSQL**: GORM 연결 풀
- **Qdrant**: gRPC 연결 풀
- **Elasticsearch**: HTTP 연결 풀

---

## 9. 참고 자료

- Embedding 파이프라인 개요: `docs/embedding_pipeline_overview.md`
- 배치 처리: `docs/embedding_batch_processing.md`
- PostgreSQL Repository: `internal/application/repository/retriever/postgres/`
- Qdrant Repository: `internal/application/repository/retriever/qdrant/`
- Elasticsearch Repository: `internal/application/repository/retriever/elasticsearch/`
