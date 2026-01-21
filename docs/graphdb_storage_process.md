# GraphDB 저장 프로세스 상세

## 개요

이 문서는 추출된 GraphData를 Neo4j에 저장하는 상세한 프로세스를 설명합니다.

---

## 1. 저장 프로세스 개요

```
[GraphData]
    ↓
[Neo4jRepository.AddGraph()]
    ↓
[Neo4j Session 생성]
    ↓
[Write Transaction 시작]
    ↓
┌─────────────────────────────┐
│ 1. Node 저장              │
│    - apoc.merge.node()    │
│    - Chunks 배열 업데이트 │
└─────────────────────────────┘
    ↓
┌─────────────────────────────┐
│ 2. Relationship 저장       │
│    - apoc.merge.node()     │
│    - apoc.merge.relationship│
└─────────────────────────────┘
    ↓
[Transaction 커밋]
    ↓
[Session 종료]
```

---

## 2. Neo4jRepository 구조

### 2.1 Repository 정의

**위치**: `internal/application/repository/retriever/neo4j/repository.go`

```go
type Neo4jRepository struct {
    driver     neo4j.Driver
    nodePrefix string // "ENTITY"
}
```

### 2.2 Labels 생성

**메서드**: `Labels(namespace types.NameSpace) []string`

```go
func (n *Neo4jRepository) Labels(namespace types.NameSpace) []string {
    res := make([]string, 0)
    for _, label := range namespace.Labels() {
        res = append(res, n.nodePrefix+_remove_hyphen(label))
    }
    return res
}
```

**예시**:
- `namespace = {KnowledgeBase: "kb-123", Knowledge: "doc-456"}`
- `Labels = ["ENTITYkb_123", "ENTITYdoc_456"]`

**주의사항**: 하이픈(`-`)은 언더스코어(`_`)로 변환됩니다.

---

## 3. AddGraph 메서드

### 3.1 메서드 시그니처

**위치**: `internal/application/repository/retriever/neo4j/repository.go` (라인 45-57)

```go
func (n *Neo4jRepository) AddGraph(
    ctx context.Context,
    namespace types.NameSpace,
    graphs []*types.GraphData,
) error
```

### 3.2 처리 흐름

```go
for _, graph := range graphs {
    if err := n.addGraph(ctx, namespace, graph); err != nil {
        return err
    }
}
```

각 GraphData를 순차적으로 처리합니다.

---

## 4. addGraph 메서드 (내부 구현)

### 4.1 Session 생성

**위치**: `internal/application/repository/retriever/neo4j/repository.go` (라인 60-63)

```go
session := n.driver.NewSession(ctx, neo4j.SessionConfig{
    AccessMode: neo4j.AccessModeWrite,
})
defer session.Close(ctx)
```

### 4.2 Write Transaction 실행

```go
_, err := session.ExecuteWrite(ctx, func(tx neo4j.ManagedTransaction) (interface{}, error) {
    // Node 저장
    // Relationship 저장
    return nil, nil
})
```

---

## 5. Node 저장 프로세스

### 5.1 Node 데이터 준비

**위치**: `internal/application/repository/retriever/neo4j/repository.go` (라인 72-81)

```go
nodeData := []map[string]interface{}{}
for _, node := range graph.Node {
    nodeData = append(nodeData, map[string]interface{}{
        "name":         node.Name,
        "knowledge_id": namespace.Knowledge,
        "props":        map[string][]string{"attributes": node.Attributes},
        "chunks":       node.Chunks,
        "labels":       n.Labels(namespace),
    })
}
```

**데이터 구조**:
- `name`: Node 이름 (Entity 이름)
- `knowledge_id`: Knowledge ID (네임스페이스)
- `props`: 속성 맵 (`attributes` 배열)
- `chunks`: Chunk ID 배열
- `labels`: Node 레이블 (KnowledgeBase + Knowledge)

### 5.2 Node 병합 쿼리

**Cypher 쿼리**:

```cypher
UNWIND $data AS row
CALL apoc.merge.node(
    row.labels,                    // Labels
    {name: row.name, kg: row.knowledge_id},  // Match properties
    row.props,                     // Create properties
    {}                             // Merge properties
) YIELD node
SET node.chunks = apoc.coll.union(node.chunks, row.chunks)
RETURN distinct 'done' AS result
```

**동작 설명**:

1. **apoc.merge.node()**: 
   - Labels와 Match properties로 기존 Node 검색
   - 없으면 Create properties로 새 Node 생성
   - 있으면 Merge properties로 업데이트 (현재는 빈 객체)

2. **chunks 업데이트**:
   - `apoc.coll.union()`: 기존 chunks 배열과 새 chunks 배열을 합집합
   - 중복 제거됨

**예시**:

```cypher
// 첫 번째 저장
MERGE (n:ENTITYkb_123:ENTITYdoc_456 {name: "김철수", kg: "doc-456"})
SET n.attributes = ["인물"], n.chunks = ["chunk-1"]

// 두 번째 저장 (같은 Entity, 다른 Chunk)
MERGE (n:ENTITYkb_123:ENTITYdoc_456 {name: "김철수", kg: "doc-456"})
SET n.chunks = ["chunk-1", "chunk-2"]  // 자동으로 합집합
```

### 5.3 쿼리 실행

```go
if _, err := tx.Run(ctx, node_import_query, map[string]interface{}{
    "data": nodeData,
}); err != nil {
    return nil, fmt.Errorf("failed to create nodes: %v", err)
}
```

---

## 6. Relationship 저장 프로세스

### 6.1 Relationship 데이터 준비

**위치**: `internal/application/repository/retriever/neo4j/repository.go` (라인 94-104)

```go
relData := []map[string]interface{}{}
for _, rel := range graph.Relation {
    relData = append(relData, map[string]interface{}{
        "source":        rel.Node1,
        "target":        rel.Node2,
        "knowledge_id":  namespace.Knowledge,
        "type":          rel.Type,
        "source_labels": n.Labels(namespace),
        "target_labels": n.Labels(namespace),
    })
}
```

**데이터 구조**:
- `source`: Source Node 이름
- `target`: Target Node 이름
- `knowledge_id`: Knowledge ID
- `type`: Relationship 타입
- `source_labels`: Source Node 레이블
- `target_labels`: Target Node 레이블

### 6.2 Relationship 병합 쿼리

**Cypher 쿼리**:

```cypher
UNWIND $data AS row
CALL apoc.merge.node(
    row.source_labels,
    {name: row.source, kg: row.knowledge_id},
    {},
    {}
) YIELD node as source
CALL apoc.merge.node(
    row.target_labels,
    {name: row.target, kg: row.knowledge_id},
    {},
    {}
) YIELD node as target
CALL apoc.merge.relationship(
    source,
    row.type,
    {},
    row.attributes,
    target
) YIELD rel
RETURN distinct 'done'
```

**동작 설명**:

1. **Source Node 병합**: 
   - Source Node가 없으면 생성
   - 있으면 기존 Node 사용

2. **Target Node 병합**:
   - Target Node가 없으면 생성
   - 있으면 기존 Node 사용

3. **Relationship 병합**:
   - `apoc.merge.relationship()`: Source와 Target 사이의 Relationship 병합
   - Relationship 타입이 일치하면 기존 Relationship 사용
   - 없으면 새 Relationship 생성

**주의사항**: 
- `row.attributes`는 현재 쿼리에서 사용되지 않음 (빈 객체 `{}`로 전달)
- Relationship에 속성을 추가하려면 쿼리 수정 필요

### 6.3 쿼리 실행

```go
if _, err := tx.Run(ctx, rel_import_query, map[string]interface{}{
    "data": relData,
}); err != nil {
    return nil, fmt.Errorf("failed to create relationships: %v", err)
}
```

---

## 7. Neo4j 데이터 구조

### 7.1 Node 구조

```cypher
(:ENTITYkb_123:ENTITYdoc_456 {
    name: "김철수",
    kg: "doc-456",
    attributes: ["인물"],
    chunks: ["chunk-1", "chunk-2"]
})
```

**속성**:
- `name`: Entity 이름 (고유 식별자와 함께 사용)
- `kg`: Knowledge ID (네임스페이스)
- `attributes`: Entity 속성 배열
- `chunks`: 관련 Chunk ID 배열

### 7.2 Relationship 구조

```cypher
(:ENTITYkb_123:ENTITYdoc_456 {name: "김철수"})
-[소속 {
    // 현재는 속성 없음
}]->
(:ENTITYkb_123:ENTITYdoc_456 {name: "삼성전자"})
```

**Relationship 타입**: ExtractConfig의 Tags에서 정의된 타입 사용

---

## 8. 네임스페이스 관리

### 8.1 NameSpace 구조

**위치**: `internal/types/extract_graph.go` (라인 155-171)

```go
type NameSpace struct {
    KnowledgeBase string
    Knowledge     string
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

### 8.2 네임스페이스 사용 목적

1. **데이터 격리**: KnowledgeBase와 Knowledge별로 데이터 분리
2. **레이블 관리**: Neo4j Label로 계층 구조 표현
3. **삭제 관리**: Knowledge 삭제 시 해당 네임스페이스의 데이터만 삭제

---

## 9. 삭제 프로세스

### 9.1 DelGraph 메서드

**위치**: `internal/application/repository/retriever/neo4j/repository.go` (라인 117-161)

```go
func (n *Neo4jRepository) DelGraph(
    ctx context.Context,
    namespaces []types.NameSpace,
) error
```

### 9.2 삭제 쿼리

**Relationship 삭제**:

```cypher
CALL apoc.periodic.iterate(
    "MATCH (n:` + labelExpr + ` {kg: $knowledge_id})-[r]-(m:` + labelExpr + ` {kg: $knowledge_id}) RETURN r",
    "DELETE r",
    {batchSize: 1000, parallel: true, params: {knowledge_id: $knowledge_id}}
) YIELD batches, total
RETURN total
```

**Node 삭제**:

```cypher
CALL apoc.periodic.iterate(
    "MATCH (n:` + labelExpr + ` {kg: $knowledge_id}) RETURN n",
    "DELETE n",
    {batchSize: 1000, parallel: true, params: {knowledge_id: $knowledge_id}}
) YIELD batches, total
RETURN total
```

**특징**:
- `apoc.periodic.iterate`: 대량 삭제를 배치로 처리
- `batchSize: 1000`: 한 번에 1000개씩 처리
- `parallel: true`: 병렬 처리

---

## 10. 검색 프로세스

### 10.1 SearchNode 메서드

**위치**: `internal/application/repository/retriever/neo4j/repository.go` (라인 163-228)

```go
func (n *Neo4jRepository) SearchNode(
    ctx context.Context,
    namespace types.NameSpace,
    nodes []string,
) (*types.GraphData, error)
```

### 10.2 검색 쿼리

```cypher
MATCH (n:` + labelExpr + `)-[r]-(m:` + labelExpr + `)
WHERE ANY(nodeText IN $nodes WHERE n.name CONTAINS nodeText)
RETURN n, r, m
```

**동작**:
- Node 이름에 `nodes` 배열의 텍스트가 포함된 Node와 연결된 모든 Node와 Relationship 반환

---

## 11. 에러 처리

### 11.1 주요 에러 케이스

1. **Neo4j Driver 없음**: 
   ```go
   if n.driver == nil {
       logger.Warnf(ctx, "NOT SUPPORT RETRIEVE GRAPH")
       return nil
   }
   ```

2. **Node 생성 실패**: Transaction 롤백
3. **Relationship 생성 실패**: Transaction 롤백
4. **Session 생성 실패**: 에러 반환

### 11.2 Transaction 관리

- Write Transaction은 자동으로 커밋/롤백
- 에러 발생 시 자동 롤백
- Session은 `defer`로 자동 종료

---

## 12. 성능 최적화

### 12.1 배치 처리

- Node와 Relationship을 각각 배치로 처리
- `UNWIND`를 사용하여 배열을 한 번에 처리

### 12.2 병합 전략

- `apoc.merge.node()`: 중복 생성 방지
- `apoc.coll.union()`: Chunks 배열 자동 병합

### 12.3 인덱스 권장사항

Neo4j에서 다음 인덱스 생성 권장:

```cypher
CREATE INDEX node_name_kg IF NOT EXISTS
FOR (n:ENTITYkb_123)
ON (n.name, n.kg);

CREATE INDEX relationship_type IF NOT EXISTS
FOR ()-[r:소속]-()
ON (r.type);
```

---

## 13. 관련 문서

- [GraphDB 파이프라인 개요](./graphdb_pipeline_overview.md)
- [GraphDB 추출 프로세스 상세](./graphdb_extraction_process.md)
- [GraphDB 데이터 구조](./graphdb_data_structures.md)
