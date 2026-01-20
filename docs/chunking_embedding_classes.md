# Chunking과 Embedding 작업 클래스 및 메서드 정리

## 개요

문서 업로드 후 비동기 작업으로 수행되는 chunking과 embedding 작업을 담당하는 클래스와 메서드를 정리합니다.

## 데이터 스키마

### Chunk 테이블 스키마

**위치**: `migrations/versioned/000000_init.up.sql` (라인 178-198)

주요 필드:
- `id`: Chunk의 고유 식별자 (UUID)
- `tenant_id`: 멀티테넌트 격리를 위한 테넌트 ID
- `knowledge_id`: 부모 Knowledge 문서 ID
- `knowledge_base_id`: 소속 Knowledge Base ID
- `content`: Chunk의 실제 텍스트 내용
- `chunk_index`: 원본 문서 내에서의 순서 인덱스
- `start_at`, `end_at`: 원본 텍스트 내에서의 문자 위치 범위
- `pre_chunk_id`, `next_chunk_id`: 이전/다음 Chunk와의 연결 관계
- `chunk_type`: Chunk 타입 (`text`, `image_ocr`, `image_caption`, `summary`, `entity`, `relationship`, `faq` 등)
- `parent_chunk_id`: 부모 Chunk ID (예: 이미지 Chunk의 경우 원본 텍스트 Chunk)
- `image_info`: 이미지 정보 (JSON 형식)
- `relation_chunks`: 관계 Chunk ID 목록 (JSON)

### IndexInfo 구조

**위치**: `internal/types/embedding.go` (라인 28-41)

```go
type IndexInfo struct {
    ID              string     // 고유 식별자
    Content         string     // 인덱싱할 텍스트 내용
    SourceID        string     // 소스 문서 ID
    SourceType      SourceType // 소스 타입 (Chunk, Passage, Summary)
    ChunkID         string     // Chunk ID
    KnowledgeID     string     // Knowledge ID
    KnowledgeBaseID string     // Knowledge Base ID
    KnowledgeType   string     // Knowledge 타입
    TagID           string     // 태그 ID
    IsEnabled       bool       // 검색 가능 여부
    IsRecommended   bool       // 추천 여부
}
```

---

## 1. Chunking 작업

### 1.1 Python DocReader 서비스 (외부 gRPC 서비스)

#### 클래스: `BaseParser`
**파일**: `docreader/parser/base_parser.py`
- **라인**: 29-421
- **설명**: 문서 파싱의 기본 클래스

**주요 메서드**:
- `parse(content: bytes) -> Document` (라인 386)
  - 문서 내용을 파싱하여 Document 객체 반환
  - 내부적으로 `parse_into_text()` 호출
  - `TextSplitter`를 사용하여 텍스트를 청크로 분할

#### 클래스: `TextSplitter`
**파일**: `docreader/splitter/splitter.py`
- **라인**: 31-147
- **설명**: 텍스트를 청크로 분할하는 클래스

**주요 메서드**:
- `split_text(text: str) -> List[Tuple[int, int, str]]` (라인 116)
  - 텍스트를 청크로 분할
  - 청크 크기, 오버랩, 구분자 설정에 따라 분할
  - 보호된 패턴(수식, 이미지, 링크, 테이블 등) 유지
  - 반환값: (시작위치, 끝위치, 청크텍스트) 튜플 리스트

**설정 파라미터**:
- `chunk_size`: 기본값 512 (토큰/문자)
- `chunk_overlap`: 기본값 100 (토큰)
- `separators`: 기본값 `["\n", "。", " "]`
- `protected_regex`: 보호할 정규식 패턴 (수식, 이미지, 링크, 테이블, 코드 블록 등)

### 1.2 Go 서비스에서 DocReader 호출

#### 메서드: `ProcessDocument`
**파일**: `internal/application/service/knowledge.go`
- **라인**: 6163-6408
- **클래스**: `knowledgeService`
- **설명**: 비동기 문서 처리 작업 핸들러

**Chunking 관련 호출**:
- **파일 업로드 시** (라인 6364-6398):
  ```go
  fileResp, err := s.docReaderClient.ReadFromFile(ctx, &proto.ReadFromFileRequest{
      FileContent: contentBytes,
      FileName:    payload.FileName,
      FileType:    payload.FileType,
      ReadConfig: &proto.ReadConfig{
          ChunkSize:        int32(kb.ChunkingConfig.ChunkSize),
          ChunkOverlap:     int32(kb.ChunkingConfig.ChunkOverlap),
          Separators:       kb.ChunkingConfig.Separators,
          EnableMultimodal: payload.EnableMultimodel,
          // ... storage config, VLM config
      },
  })
  ```

- **URL 업로드 시** (라인 6278-6300):
  ```go
  urlResp, err := s.docReaderClient.ReadFromURL(ctx, &proto.ReadFromURLRequest{
      Url:   payload.URL,
      Title: knowledge.Title,
      ReadConfig: &proto.ReadConfig{
          ChunkSize:        int32(kb.ChunkingConfig.ChunkSize),
          ChunkOverlap:     int32(kb.ChunkingConfig.ChunkOverlap),
          Separators:       kb.ChunkingConfig.Separators,
          // ...
      },
  })
  ```

**Chunking 설정 소스**:
- `kb.ChunkingConfig.ChunkSize`: 청크 크기
- `kb.ChunkingConfig.ChunkOverlap`: 청크 오버랩
- `kb.ChunkingConfig.Separators`: 텍스트 구분자

---

## 2. Embedding 작업

### 2.1 메인 처리 메서드: `processChunks`

#### 메서드: `processChunks`
**파일**: `internal/application/service/knowledge.go`
- **라인**: 1025-1442
- **클래스**: `knowledgeService`
- **설명**: 청크를 처리하고 임베딩을 생성하는 핵심 메서드

**주요 처리 단계**:

1. **임베딩 모델 조회** (라인 1054):
   ```go
   embeddingModel, err := s.modelService.GetEmbeddingModel(ctx, kb.EmbeddingModelID)
   ```

2. **기존 데이터 정리** (라인 1061-1087):
   - 기존 chunks 삭제
   - 기존 인덱스 데이터 삭제
   - 기존 그래프 데이터 삭제

3. **Chunk 객체 생성** (라인 1140-1256):
   - Proto Chunk를 types.Chunk로 변환
   - 텍스트 Chunk, OCR Chunk, Caption Chunk 생성
   - 이미지 정보 처리

4. **Chunk 저장** (라인 1331):
   ```go
   err := s.chunkService.CreateChunks(ctx, insertChunks)
   ```

5. **임베딩 생성 및 인덱싱** (라인 1352):
   ```go
   err = retrieveEngine.BatchIndex(ctx, embeddingModel, indexInfoList)
   ```

### 2.2 Embedding 생성: `BatchIndex`

#### 메서드: `BatchIndex`
**파일**: `internal/application/service/retriever/composite.go`
- **라인**: 220-246
- **클래스**: `CompositeRetrieveEngine`
- **설명**: 여러 인덱스 정보를 배치로 처리하여 임베딩 생성 및 저장

**처리 흐름**:
1. 중복 제거 (라인 227)
2. 등록된 모든 retrieve engine에 대해 동시 실행 (라인 228-239)
3. 각 engine의 `BatchIndex` 호출

#### 메서드: `BatchIndex` (KeywordsVectorHybrid)
**파일**: `internal/application/service/retriever/keywords_vector_hybrid_indexer.go`
- **라인**: 63-112
- **클래스**: `KeywordsVectorHybridRetrieveEngineService`
- **설명**: 키워드+벡터 하이브리드 검색 엔진의 배치 인덱싱

**임베딩 생성** (라인 78):
```go
embeddings, err = embedder.BatchEmbedWithPool(ctx, embedder, contentList)
```

**배치 저장** (라인 98, 102):
- `concurrentBatchSave()`: 동시 배치 저장
- `boundedConcurrentBatchSave()`: 제한된 동시성으로 배치 저장

### 2.3 Embedding 모델 인터페이스

#### 인터페이스: `Embedder`
**파일**: `internal/models/embedding/embedder.go`
- **라인**: 13-35
- **설명**: 텍스트를 벡터로 변환하는 인터페이스

**주요 메서드**:
- `Embed(ctx context.Context, text string) ([]float32, error)`: 단일 텍스트 임베딩
- `BatchEmbed(ctx context.Context, texts []string) ([][]float32, error)`: 배치 임베딩
- `BatchEmbedWithPool(ctx context.Context, model Embedder, texts []string) ([][]float32, error)`: 풀을 사용한 배치 임베딩
- `GetDimensions() int`: 벡터 차원 수 반환

**구현 클래스들**:
- `OpenAIEmbedder` (`internal/models/embedding/openai.go`)
- `OllamaEmbedder` (`internal/models/embedding/ollama.go`)
- `JinaEmbedder` (`internal/models/embedding/jina.go`)
- `AliyunEmbedder` (`internal/models/embedding/aliyun.go`)
- `VolcengineEmbedder` (`internal/models/embedding/volcengine.go`)

### 2.4 배치 임베딩 처리

#### 클래스: `batchEmbedder`
**파일**: `internal/models/embedding/batch.go`
- **라인**: 13-91
- **설명**: 고루틴 풀을 사용한 배치 임베딩 처리

**주요 메서드**:
- `BatchEmbedWithPool(ctx context.Context, model Embedder, texts []string) ([][]float32, error)` (라인 26)
  - 고루틴 풀을 사용하여 청크를 병렬로 처리
  - 배치 크기: 환경변수 `BATCH_EMBED_SIZE` (기본값: 5)
  - 각 배치를 고루틴 풀에 제출하여 병렬 처리

**처리 흐름**:
1. 텍스트를 배치로 분할
2. 각 배치를 고루틴 풀에 제출
3. 각 고루틴에서 `model.BatchEmbed()` 호출
4. 모든 작업 완료 대기
5. 결과 수집 및 반환

---

## 3. 전체 실행 흐름

### 3.1 Chunking 흐름

```
ProcessDocument (knowledge.go:6163)
  ↓
docReaderClient.ReadFromFile/ReadFromURL
  ↓ (gRPC 호출)
Python DocReader 서비스
  ↓
BaseParser.parse() (base_parser.py:386)
  ↓
TextSplitter.split_text() (splitter.py:116)
  ↓
Chunk 리스트 반환 (proto.Chunk)
  ↓
processChunks() 호출 (knowledge.go:6402)
```

### 3.2 Embedding 흐름

```
processChunks() (knowledge.go:1025)
  ↓
embeddingModel 조회 (knowledge.go:1054)
  ↓
IndexInfo 리스트 생성 (knowledge.go:1282-1293)
  ↓
retrieveEngine.BatchIndex() (knowledge.go:1352)
  ↓
CompositeRetrieveEngine.BatchIndex() (composite.go:220)
  ↓
KeywordsVectorHybridRetrieveEngineService.BatchIndex() (keywords_vector_hybrid_indexer.go:63)
  ↓
embedder.BatchEmbedWithPool() (keywords_vector_hybrid_indexer.go:78)
  ↓
batchEmbedder.BatchEmbedWithPool() (batch.go:26)
  ↓
각 Embedder 구현체의 BatchEmbed() 호출
  ↓
벡터 DB에 저장 (Postgres/Qdrant/Elasticsearch 등)
```

---

## 4. 주요 설정 및 파라미터

### 4.1 Chunking 설정
- **위치**: Knowledge Base의 `ChunkingConfig`
- **파라미터**:
  - `ChunkSize`: 청크 크기 (기본값: 512)
  - `ChunkOverlap`: 청크 오버랩 (기본값: 50-100)
  - `Separators`: 텍스트 구분자 (예: `["\n\n", "\n", "。"]`)

### 4.2 Embedding 설정
- **모델**: Knowledge Base의 `EmbeddingModelID`
- **배치 크기**: 환경변수 `BATCH_EMBED_SIZE` (기본값: 5)
- **동시성**: 최대 5개 배치 동시 처리

### 4.3 저장소 설정
- **Postgres**: `pgvector` 확장 사용
- **Qdrant**: 벡터 전용 DB
- **Elasticsearch**: 벡터 + 키워드 하이브리드 검색

---

## 5. 관련 인터페이스 및 타입

### 5.1 인터페이스
- `interfaces.KnowledgeService` - Knowledge 서비스 인터페이스
- `interfaces.RetrieveEngine` - 검색 엔진 인터페이스
- `embedding.Embedder` - 임베딩 모델 인터페이스

### 5.2 타입
- `types.Chunk` - Chunk 데이터 구조
- `types.IndexInfo` - 인덱스 정보 구조
- `types.DocumentProcessPayload` - 문서 처리 작업 페이로드
- `proto.Chunk` - gRPC Chunk 프로토콜 버퍼 타입

---

## 6. 에러 처리 및 재시도

### 6.1 Chunking 에러
- DocReader 서비스 호출 실패 시 재시도 (Asynq 자동 재시도)
- 최대 재시도 횟수 도달 시 `ParseStatus = "failed"`로 설정

### 6.2 Embedding 에러
- `BatchEmbedWithPool` 실패 시 최대 5회 재시도 (라인 77-85)
- 재시도 간격: 100ms
- 실패 시 chunks 및 인덱스 데이터 정리 후 상태 업데이트

---

## 7. 성능 최적화

### 7.1 Chunking
- Python 서비스에서 병렬 처리
- 보호된 패턴 유지로 품질 보장

### 7.2 Embedding
- 고루틴 풀을 사용한 병렬 처리
- 배치 단위 처리로 효율성 향상
- 동시 배치 저장으로 I/O 최적화
