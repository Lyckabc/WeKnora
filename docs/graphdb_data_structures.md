# GraphDB 데이터 구조

## 개요

이 문서는 GraphDB 파이프라인에서 사용되는 모든 데이터 구조를 상세히 설명합니다.

---

## 1. 타입 정의 개요

### 1.1 주요 타입 위치

- **Extract Graph Types**: `internal/types/extract_graph.go`
- **Graph Types**: `internal/types/graph.go`
- **Task Payloads**: `internal/types/extract_graph.go`

---

## 2. GraphData

### 2.1 정의

**위치**: `internal/types/extract_graph.go` (라인 149-153)

```go
type GraphData struct {
    Text     string           `json:"text,omitempty"`
    Node     []*GraphNode     `json:"node,omitempty"`
    Relation []*GraphRelation `json:"relation,omitempty"`
}
```

### 2.2 필드 설명

| 필드 | 타입 | 설명 |
|------|------|------|
| `Text` | `string` | 원본 텍스트 (선택적) |
| `Node` | `[]*GraphNode` | 그래프 노드 리스트 (Entity) |
| `Relation` | `[]*GraphRelation` | 그래프 관계 리스트 |

### 2.3 사용 예시

```go
graph := &types.GraphData{
    Text: "김철수는 삼성전자에서 근무합니다.",
    Node: []*types.GraphNode{
        {Name: "김철수", Attributes: []string{"인물"}},
        {Name: "삼성전자", Attributes: []string{"기업"}},
    },
    Relation: []*types.GraphRelation{
        {Node1: "김철수", Node2: "삼성전자", Type: "소속"},
    },
}
```

---

## 3. GraphNode

### 3.1 정의

**위치**: `internal/types/extract_graph.go` (라인 136-140)

```go
type GraphNode struct {
    Name       string   `json:"name,omitempty"`
    Chunks     []string `json:"chunks,omitempty"`
    Attributes []string `json:"attributes,omitempty"`
}
```

### 3.2 필드 설명

| 필드 | 타입 | 설명 |
|------|------|------|
| `Name` | `string` | Entity 이름 (필수) |
| `Chunks` | `[]string` | 이 Entity가 추출된 Chunk ID 리스트 |
| `Attributes` | `[]string` | Entity 속성 리스트 (예: "인물", "기업") |

### 3.3 Chunks 필드

- **추가 시점**: `ChunkExtractService.Handle()`에서 GraphData 생성 후
- **용도**: Entity가 어떤 Chunk에서 추출되었는지 추적
- **Neo4j 저장**: Node의 `chunks` 속성으로 저장

### 3.4 사용 예시

```go
node := &types.GraphNode{
    Name:       "김철수",
    Chunks:     []string{"chunk-uuid-123"},
    Attributes: []string{"인물", "연구원"},
}
```

---

## 4. GraphRelation

### 4.1 정의

**위치**: `internal/types/extract_graph.go` (라인 142-147)

```go
type GraphRelation struct {
    Node1 string `json:"node1,omitempty"`
    Node2 string `json:"node2,omitempty"`
    Type  string `json:"type,omitempty"`
}
```

### 4.2 필드 설명

| 필드 | 타입 | 설명 |
|------|------|------|
| `Node1` | `string` | Source Entity 이름 |
| `Node2` | `string` | Target Entity 이름 |
| `Type` | `string` | Relationship 타입 (ExtractConfig.Tags에서 정의) |

### 4.3 방향성

- **방향성 있음**: `Node1` → `Node2`
- **Neo4j 저장**: Directed Relationship으로 저장

### 4.4 사용 예시

```go
relation := &types.GraphRelation{
    Node1: "김철수",
    Node2: "삼성전자",
    Type:  "소속",
}
```

---

## 5. NameSpace

### 5.1 정의

**위치**: `internal/types/extract_graph.go` (라인 155-171)

```go
type NameSpace struct {
    KnowledgeBase string `json:"knowledge_base"`
    Knowledge     string `json:"knowledge"`
}

func (n NameSpace) Labels() []string {
    res := make([]string, 0)
    if n.KnowledgeBase != "" {
        res = append(res, n.KnowledgeBase)
    }
    if n.Knowledge != "" {
        res = append(res, n.Knowledge)
    }
    return res
}
```

### 5.2 필드 설명

| 필드 | 타입 | 설명 |
|------|------|------|
| `KnowledgeBase` | `string` | KnowledgeBase ID |
| `Knowledge` | `string` | Knowledge ID |

### 5.3 Labels() 메서드

- **용도**: Neo4j Label 생성
- **예시**: `["kb-123", "doc-456"]`
- **변환**: `Neo4jRepository.Labels()`에서 `ENTITY` 접두사 추가

### 5.4 사용 예시

```go
namespace := types.NameSpace{
    KnowledgeBase: "kb-uuid-123",
    Knowledge:     "doc-uuid-456",
}
// Labels: ["kb-uuid-123", "doc-uuid-456"]
```

---

## 6. ExtractChunkPayload

### 6.1 정의

**위치**: `internal/types/extract_graph.go` (라인 16-21)

```go
type ExtractChunkPayload struct {
    TenantID uint64 `json:"tenant_id"`
    ChunkID  string `json:"chunk_id"`
    ModelID  string `json:"model_id"`
}
```

### 6.2 필드 설명

| 필드 | 타입 | 설명 |
|------|------|------|
| `TenantID` | `uint64` | Tenant ID |
| `ChunkID` | `string` | 추출할 Chunk ID |
| `ModelID` | `string` | 사용할 Chat Model ID |

### 6.3 사용 예시

```go
payload := types.ExtractChunkPayload{
    TenantID: 1,
    ChunkID:  "chunk-uuid-123",
    ModelID:  "gpt-4",
}
```

---

## 7. PromptTemplateStructured

### 7.1 정의

**위치**: `internal/types/extract_graph.go` (라인 129-134)

```go
type PromptTemplateStructured struct {
    Description string      `json:"description"`
    Tags        []string    `json:"tags"`
    Examples    []GraphData `json:"examples"`
}
```

### 7.2 필드 설명

| 필드 | 타입 | 설명 |
|------|------|------|
| `Description` | `string` | LLM용 시스템 프롬프트 설명 |
| `Tags` | `[]string` | 허용된 Relationship 타입 리스트 |
| `Examples` | `[]GraphData` | 예시 GraphData 리스트 |

### 7.3 사용 예시

```go
template := &types.PromptTemplateStructured{
    Description: "당신은 지식 그래프 추출 전문가입니다.",
    Tags:        []string{"소속", "작성", "관련"},
    Examples: []types.GraphData{
        {
            Text: "김철수는 삼성전자에서 근무합니다.",
            Node: []*types.GraphNode{
                {Name: "김철수", Attributes: []string{"인물"}},
                {Name: "삼성전자", Attributes: []string{"기업"}},
            },
            Relation: []*types.GraphRelation{
                {Node1: "김철수", Node2: "삼성전자", Type: "소속"},
            },
        },
    },
}
```

---

## 8. Entity (GraphBuilder용)

### 8.1 정의

**위치**: `internal/types/graph.go` (라인 6-16)

```go
type Entity struct {
    ID          string   // Unique identifier for the entity
    ChunkIDs    []string // References to document chunks where this entity appears
    Frequency   int      `json:"-"`           // Number of occurrences in the corpus
    Degree      int      `json:"-"`           // Number of connections to other entities
    Title       string   `json:"title"`       // Display name of the entity
    Type        string   `json:"type"`        // Classification of the entity
    Description string   `json:"description"` // Brief explanation or context about the entity
}
```

### 8.2 GraphNode와의 차이점

| 항목 | GraphNode | Entity |
|------|-----------|--------|
| **용도** | Neo4j 저장용 | GraphBuilder 내부 처리용 |
| **ID** | 없음 (Name으로 식별) | UUID |
| **Frequency** | 없음 | 있음 (발생 빈도) |
| **Degree** | 없음 | 있음 (연결 수) |
| **Type** | 없음 | 있음 (Entity 분류) |
| **Description** | 없음 | 있음 (Entity 설명) |

**참고**: `Entity`는 `GraphBuilder`에서 사용되며, `GraphNode`는 Neo4j 저장에 사용됩니다.

---

## 9. Relationship (GraphBuilder용)

### 9.1 정의

**위치**: `internal/types/graph.go` (라인 18-29)

```go
type Relationship struct {
    ID             string   `json:"-"`           // Unique identifier for the relationship
    ChunkIDs       []string `json:"-"`           // References to document chunks
    CombinedDegree int      `json:"-"`           // Sum of degrees of the connected entities
    Weight         float64  `json:"-"`           // Strength of the relationship
    Source         string   `json:"source"`      // ID of the entity where the relationship starts
    Target         string   `json:"target"`      // ID of the entity where the relationship ends
    Description    string   `json:"description"` // Description of how these entities are related
    Strength       int      `json:"strength"`    // Normalized measure (1-10)
}
```

### 9.2 GraphRelation과의 차이점

| 항목 | GraphRelation | Relationship |
|------|--------------|--------------|
| **용도** | Neo4j 저장용 | GraphBuilder 내부 처리용 |
| **ID** | 없음 | UUID |
| **Weight** | 없음 | 있음 (PMI 기반 가중치) |
| **Strength** | 없음 | 있음 (1-10) |
| **Description** | 없음 | 있음 (관계 설명) |
| **CombinedDegree** | 없음 | 있음 (연결된 Entity의 Degree 합) |

**참고**: `Relationship`은 `GraphBuilder`에서 사용되며, `GraphRelation`은 Neo4j 저장에 사용됩니다.

---

## 10. 데이터 변환 흐름

### 10.1 Chunk → GraphData

```
[Chunk.Content]
    ↓
[Extractor.Extract()]
    ↓
[LLM 응답 파싱]
    ↓
[GraphData]
    ├── Node: []*GraphNode
    └── Relation: []*GraphRelation
```

### 10.2 GraphData → Neo4j

```
[GraphData]
    ↓
[Neo4jRepository.AddGraph()]
    ↓
[Node 데이터 변환]
    ├── Name → name
    ├── Attributes → attributes
    └── Chunks → chunks
    ↓
[Relation 데이터 변환]
    ├── Node1 → source
    ├── Node2 → target
    └── Type → relationship type
    ↓
[Neo4j Node & Relationship]
```

---

## 11. JSON 형식

### 11.1 LLM 응답 형식

```json
[
  {
    "entity": "김철수",
    "entity_attributes": ["인물"]
  },
  {
    "entity": "삼성전자",
    "entity_attributes": ["기업"]
  },
  {
    "entity1": "김철수",
    "entity2": "삼성전자",
    "relation": "소속"
  }
]
```

### 11.2 GraphData JSON 형식

```json
{
  "text": "김철수는 삼성전자에서 근무합니다.",
  "node": [
    {
      "name": "김철수",
      "chunks": ["chunk-uuid-123"],
      "attributes": ["인물"]
    },
    {
      "name": "삼성전자",
      "chunks": ["chunk-uuid-123"],
      "attributes": ["기업"]
    }
  ],
  "relation": [
    {
      "node1": "김철수",
      "node2": "삼성전자",
      "type": "소속"
    }
  ]
}
```

---

## 12. Neo4j 저장 형식

### 12.1 Node 속성

```cypher
{
    name: "김철수",
    kg: "doc-uuid-456",
    attributes: ["인물"],
    chunks: ["chunk-uuid-123"]
}
```

### 12.2 Relationship 타입

```cypher
(:ENTITYkb_123:ENTITYdoc_456 {name: "김철수"})
-[소속]->
(:ENTITYkb_123:ENTITYdoc_456 {name: "삼성전자"})
```

---

## 13. 관련 문서

- [GraphDB 파이프라인 개요](./graphdb_pipeline_overview.md)
- [GraphDB 추출 프로세스 상세](./graphdb_extraction_process.md)
- [GraphDB 저장 프로세스 상세](./graphdb_storage_process.md)
