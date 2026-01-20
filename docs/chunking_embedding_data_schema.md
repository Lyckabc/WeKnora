# Chunking & Embedding 데이터 스키마

## 개요

이 문서는 WeKnora 시스템에서 사용하는 Chunking과 Embedding 작업과 관련된 데이터 스키마를 상세히 설명합니다.

---

## 1. Chunk 테이블 스키마

### 1.1 테이블 정의

**위치**: `migrations/versioned/000000_init.up.sql` (라인 178-198)

```sql
CREATE TABLE IF NOT EXISTS chunks (
    id VARCHAR(36) PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id INTEGER NOT NULL,
    knowledge_base_id VARCHAR(36) NOT NULL,
    knowledge_id VARCHAR(36) NOT NULL,
    content TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    is_enabled BOOLEAN NOT NULL DEFAULT true,
    start_at INTEGER NOT NULL,
    end_at INTEGER NOT NULL,
    pre_chunk_id VARCHAR(36),
    next_chunk_id VARCHAR(36),
    chunk_type VARCHAR(20) NOT NULL DEFAULT 'text',
    parent_chunk_id VARCHAR(36),
    image_info TEXT,
    relation_chunks JSONB,
    indirect_relation_chunks JSONB,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    deleted_at TIMESTAMP WITH TIME ZONE
);
```

### 1.2 필드 상세 설명

#### 기본 식별자 필드

| 필드명 | 타입 | 설명 |
|--------|------|------|
| `id` | VARCHAR(36) | Chunk의 고유 식별자 (UUID 형식) |
| `tenant_id` | INTEGER | 멀티테넌트 격리를 위한 테넌트 ID |
| `knowledge_base_id` | VARCHAR(36) | 소속 Knowledge Base ID |
| `knowledge_id` | VARCHAR(36) | 부모 Knowledge 문서 ID |

#### 내용 필드

| 필드명 | 타입 | 설명 |
|--------|------|------|
| `content` | TEXT | Chunk의 실제 텍스트 내용 |
| `chunk_index` | INTEGER | 원본 문서 내에서의 순서 인덱스 (0부터 시작) |
| `is_enabled` | BOOLEAN | Chunk가 검색 가능한지 여부 (기본값: true) |

#### 위치 정보 필드

| 필드명 | 타입 | 설명 |
|--------|------|------|
| `start_at` | INTEGER | 원본 텍스트 내에서의 시작 문자 위치 (0부터 시작) |
| `end_at` | INTEGER | 원본 텍스트 내에서의 끝 문자 위치 (포함하지 않음) |

#### 연결 관계 필드

| 필드명 | 타입 | 설명 |
|--------|------|------|
| `pre_chunk_id` | VARCHAR(36) | 이전 Chunk의 ID (문서 순서상 앞선 Chunk) |
| `next_chunk_id` | VARCHAR(36) | 다음 Chunk의 ID (문서 순서상 다음 Chunk) |
| `parent_chunk_id` | VARCHAR(36) | 부모 Chunk ID (예: 이미지 OCR/Caption Chunk의 경우 원본 텍스트 Chunk) |

#### 타입 및 메타데이터 필드

| 필드명 | 타입 | 설명 |
|--------|------|------|
| `chunk_type` | VARCHAR(20) | Chunk 타입 (기본값: 'text') |
| `image_info` | TEXT | 이미지 정보 (JSON 형식 문자열) |
| `relation_chunks` | JSONB | 관계 Chunk ID 목록 (JSON 배열) |
| `indirect_relation_chunks` | JSONB | 간접 관계 Chunk ID 목록 (JSON 배열) |

#### 타임스탬프 필드

| 필드명 | 타입 | 설명 |
|--------|------|------|
| `created_at` | TIMESTAMP WITH TIME ZONE | Chunk 생성 시간 |
| `updated_at` | TIMESTAMP WITH TIME ZONE | Chunk 마지막 수정 시간 |
| `deleted_at` | TIMESTAMP WITH TIME ZONE | Soft delete 마커 (NULL이 아닌 경우 삭제됨) |

### 1.3 인덱스

```sql
CREATE INDEX IF NOT EXISTS idx_chunks_tenant_kg ON chunks(tenant_id, knowledge_id);
CREATE INDEX IF NOT EXISTS idx_chunks_parent_id ON chunks(parent_chunk_id);
CREATE INDEX IF NOT EXISTS idx_chunks_chunk_type ON chunks(chunk_type);
```

### 1.4 Chunk 타입 (ChunkType)

**위치**: `internal/types/chunk.go` (라인 11-35)

| 타입 | 값 | 설명 |
|------|-----|------|
| `ChunkTypeText` | `"text"` | 일반 텍스트 Chunk (기본 타입) |
| `ChunkTypeImageOCR` | `"image_ocr"` | 이미지 OCR 텍스트 Chunk |
| `ChunkTypeImageCaption` | `"image_caption"` | 이미지 설명(Caption) Chunk |
| `ChunkTypeSummary` | `"summary"` | 문서 요약 Chunk |
| `ChunkTypeEntity` | `"entity"` | 엔티티 추출 Chunk |
| `ChunkTypeRelationship` | `"relationship"` | 관계 추출 Chunk |
| `ChunkTypeFAQ` | `"faq"` | FAQ 항목 Chunk |
| `ChunkTypeWebSearch` | `"web_search"` | 웹 검색 결과 Chunk |
| `ChunkTypeTableSummary` | `"table_summary"` | 테이블 요약 Chunk |
| `ChunkTypeTableColumn` | `"table_column"` | 테이블 컬럼 설명 Chunk |

### 1.5 ImageInfo 구조

**위치**: `internal/types/chunk.go` (라인 80-94)

`image_info` 필드는 JSON 형식으로 저장되며, `ImageInfo` 구조체 배열을 직렬화한 것입니다.

```go
type ImageInfo struct {
    URL         string `json:"url"`          // 이미지 URL (COS 저장소)
    OriginalURL string `json:"original_url"` // 원본 이미지 URL
    StartPos    int    `json:"start_pos"`   // 텍스트 내 시작 위치
    EndPos      int    `json:"end_pos"`      // 텍스트 내 끝 위치
    Caption     string `json:"caption"`     // 이미지 설명 (VLM 생성)
    OCRText     string `json:"ocr_text"`    // OCR 텍스트
}
```

**JSON 예시**:
```json
[
  {
    "url": "https://cos.example.com/image1.jpg",
    "original_url": "https://example.com/original.jpg",
    "start_pos": 100,
    "end_pos": 150,
    "caption": "A diagram showing the system architecture",
    "ocr_text": "System Architecture\nComponent A\nComponent B"
  }
]
```

### 1.6 Chunk 관계 구조

#### 1.6.1 순차 관계 (Sequential Relationship)

- `pre_chunk_id`: 이전 Chunk와의 연결
- `next_chunk_id`: 다음 Chunk와의 연결
- 문서의 순서를 유지하기 위해 사용

```
Chunk1 (id: "uuid-1") 
  → next_chunk_id: "uuid-2"
  
Chunk2 (id: "uuid-2")
  → pre_chunk_id: "uuid-1"
  → next_chunk_id: "uuid-3"
  
Chunk3 (id: "uuid-3")
  → pre_chunk_id: "uuid-2"
```

#### 1.6.2 부모-자식 관계 (Parent-Child Relationship)

- `parent_chunk_id`: 부모 Chunk와의 연결
- 주로 이미지 관련 Chunk에서 사용

```
TextChunk (id: "text-uuid", chunk_type: "text")
  ↓ parent_chunk_id
ImageOCRChunk (id: "ocr-uuid", chunk_type: "image_ocr", parent_chunk_id: "text-uuid")
ImageCaptionChunk (id: "caption-uuid", chunk_type: "image_caption", parent_chunk_id: "text-uuid")
```

#### 1.6.3 관계 Chunk (Relation Chunks)

- `relation_chunks`: 직접 관계 Chunk ID 배열
- `indirect_relation_chunks`: 간접 관계 Chunk ID 배열
- 그래프 추출 작업에서 생성

**JSON 예시**:
```json
{
  "relation_chunks": ["chunk-uuid-1", "chunk-uuid-2"],
  "indirect_relation_chunks": ["chunk-uuid-3"]
}
```

---

## 2. IndexInfo 구조

### 2.1 구조 정의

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
    KnowledgeType   string     // Knowledge 타입 (예: "faq", "manual")
    TagID           string     // 태그 ID (FAQ 우선순위 필터링에 사용)
    IsEnabled       bool       // 검색 가능 여부
    IsRecommended   bool       // 추천 여부
}
```

### 2.2 필드 상세 설명

| 필드명 | 타입 | 설명 |
|--------|------|------|
| `ID` | string | 인덱스 항목의 고유 식별자 |
| `Content` | string | 임베딩을 생성할 텍스트 내용 |
| `SourceID` | string | 원본 소스 문서의 ID |
| `SourceType` | SourceType | 소스 타입 (Chunk, Passage, Summary) |
| `ChunkID` | string | 관련 Chunk ID |
| `KnowledgeID` | string | 관련 Knowledge ID |
| `KnowledgeBaseID` | string | 관련 Knowledge Base ID |
| `KnowledgeType` | string | Knowledge 타입 (예: "faq", "manual") |
| `TagID` | string | 태그 ID (FAQ 카테고리 필터링에 사용) |
| `IsEnabled` | bool | 검색 가능 여부 |
| `IsRecommended` | bool | 추천 여부 |

### 2.3 SourceType

**위치**: `internal/types/embedding.go` (라인 3-10)

```go
type SourceType int

const (
    ChunkSourceType   SourceType = iota // 소스는 텍스트 Chunk
    PassageSourceType                   // 소스는 Passage
    SummarySourceType                   // 소스는 요약
)
```

---

## 3. Go 타입 정의

### 3.1 Chunk 구조체

**위치**: `internal/types/chunk.go` (라인 102-154)

```go
type Chunk struct {
    ID              string    `json:"id"`                       // UUID 형식 고유 식별자
    SeqID           int64     `json:"seq_id"`                   // 자동 증가 정수 ID (외부 API용)
    TenantID        uint64    `json:"tenant_id"`                // 테넌트 ID
    KnowledgeID     string    `json:"knowledge_id"`             // 부모 Knowledge ID
    KnowledgeBaseID string    `json:"knowledge_base_id"`        // Knowledge Base ID
    TagID           string    `json:"tag_id"`                   // 태그 ID (FAQ 카테고리)
    Content         string    `json:"content"`                  // 실제 텍스트 내용
    ChunkIndex      int       `json:"chunk_index"`              // 원본 문서 내 순서 인덱스
    IsEnabled       bool      `json:"is_enabled"`               // 검색 가능 여부
    Flags           ChunkFlags `json:"flags"`                   // 플래그 (추천 상태 등)
    Status          int       `json:"status"`                   // Chunk 상태
    StartAt         int       `json:"start_at"`                 // 원본 텍스트 시작 위치
    EndAt           int       `json:"end_at"`                   // 원본 텍스트 끝 위치
    PreChunkID      string    `json:"pre_chunk_id"`             // 이전 Chunk ID
    NextChunkID     string    `json:"next_chunk_id"`            // 다음 Chunk ID
    ChunkType       ChunkType `json:"chunk_type"`                // Chunk 타입
    ParentChunkID   string    `json:"parent_chunk_id"`           // 부모 Chunk ID
    RelationChunks  JSON      `json:"relation_chunks"`           // 관계 Chunk ID 배열
    IndirectRelationChunks JSON `json:"indirect_relation_chunks"` // 간접 관계 Chunk ID 배열
    Metadata        JSON      `json:"metadata"`                  // 확장 메타데이터
    ContentHash     string    `json:"content_hash"`              // 내용 해시값 (FAQ 매칭용)
    ImageInfo       string    `json:"image_info"`                // 이미지 정보 (JSON 문자열)
    CreatedAt       time.Time `json:"created_at"`                // 생성 시간
    UpdatedAt       time.Time `json:"updated_at"`                // 수정 시간
    DeletedAt       gorm.DeletedAt `json:"deleted_at"`           // 삭제 시간 (Soft delete)
}
```

### 3.2 ChunkFlags

**위치**: `internal/types/chunk.go` (라인 48-78)

비트 플래그를 사용하여 여러 Boolean 상태를 관리합니다.

```go
type ChunkFlags int

const (
    ChunkFlagRecommended ChunkFlags = 1 << 0  // 추천 가능 상태 (기본값: 1)
    // 향후 확장 가능:
    // ChunkFlagPinned ChunkFlags = 1 << 1  // 고정
    // ChunkFlagHot    ChunkFlags = 1 << 2  // 인기
)
```

**메서드**:
- `HasFlag(flag ChunkFlags) bool`: 플래그 설정 여부 확인
- `SetFlag(flag ChunkFlags) ChunkFlags`: 플래그 설정
- `ClearFlag(flag ChunkFlags) ChunkFlags`: 플래그 제거
- `ToggleFlag(flag ChunkFlags) ChunkFlags`: 플래그 토글

---

## 4. 데이터 흐름

### 4.1 Chunk 생성 흐름

```
1. DocReader 서비스 (Python)
   ↓
   proto.Chunk 생성
   (content, seq, start, end, images)

2. Go 서비스 - processChunks()
   ↓
   types.Chunk 생성
   (ID, TenantID, KnowledgeID, Content, ChunkIndex, ...)

3. 데이터베이스 저장
   ↓
   chunks 테이블에 INSERT
```

### 4.2 IndexInfo 생성 흐름

```
1. processChunks()에서 Chunk 생성 후
   ↓
2. IndexInfo 리스트 생성
   (Content, ChunkID, KnowledgeID, ...)

3. Embedding 생성 및 인덱싱
   ↓
   retrieveEngine.BatchIndex()
```

---

## 5. 데이터 관계도

```
KnowledgeBase (1)
    ↓
Knowledge (N)
    ↓
Chunk (N)
    ├── Text Chunk (chunk_type: "text")
    ├── Image OCR Chunk (chunk_type: "image_ocr", parent_chunk_id → Text Chunk)
    ├── Image Caption Chunk (chunk_type: "image_caption", parent_chunk_id → Text Chunk)
    └── ...
    
Chunk (1)
    ↓
IndexInfo (1)
    ↓
Embedding Vector (1)
    ↓
Vector Database (Postgres/Qdrant/Elasticsearch)
```

---

## 6. 주요 제약사항 및 특징

### 6.1 제약사항

1. **Soft Delete**: `deleted_at` 필드를 사용한 Soft Delete 지원
2. **멀티테넌트**: `tenant_id`를 통한 데이터 격리
3. **순서 보장**: `chunk_index`, `start_at`, `end_at`를 통한 문서 순서 유지
4. **관계 유지**: `pre_chunk_id`, `next_chunk_id`를 통한 Chunk 간 연결

### 6.2 특징

1. **다양한 Chunk 타입**: 텍스트, 이미지, FAQ 등 다양한 타입 지원
2. **계층 구조**: 부모-자식 관계를 통한 계층적 구조 지원
3. **이미지 메타데이터**: 이미지 정보를 JSON 형식으로 저장
4. **관계 추적**: 직접/간접 관계 Chunk 추적 지원

---

## 7. 참고 자료

- Chunk 타입 정의: `internal/types/chunk.go`
- IndexInfo 정의: `internal/types/embedding.go`
- 데이터베이스 마이그레이션: `migrations/versioned/000000_init.up.sql`
- Chunk 서비스: `internal/application/service/chunk.go`
- Chunk 리포지토리: `internal/application/repository/chunk.go`
