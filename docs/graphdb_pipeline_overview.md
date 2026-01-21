# GraphDB 파이프라인 개요

## 개요

이 문서는 WeKnora 시스템에서 Chunk로부터 지식 그래프(Knowledge Graph)를 추출하고 Neo4j에 저장하는 전체 파이프라인의 흐름을 설명합니다.

---

## 1. 전체 파이프라인 흐름도

```
[문서 업로드] → [Chunk 생성] → [Chunk 저장 완료]
                                      ↓
                    [processChunks() 완료 후]
                                      ↓
                    [ExtractConfig.Enabled 확인]
                                      ↓
                    [각 Chunk에 대해 Extract Task 생성]
                                      ↓
                    [비동기 작업 큐: TypeChunkExtract]
                                      ↓
                    [ChunkExtractService.Handle() 실행]
                                      ↓
                    ┌─────────────────────────────────┐
                    │ 1. Chunk 조회                    │
                    │ 2. KnowledgeBase.ExtractConfig   │
                    │    조회 및 검증                   │
                    │ 3. Chat Model 조회               │
                    │ 4. Prompt Template 구성         │
                    └─────────────────────────────────┘
                                      ↓
                    [Extractor.Extract() 호출]
                                      ↓
                    ┌─────────────────────────────────┐
                    │ LLM을 통한 Entity/Relation 추출  │
                    │ - QAPromptGenerator로 Prompt 생성│
                    │ - Chat Model 호출               │
                    │ - Formater로 응답 파싱          │
                    │ - GraphData 생성                │
                    └─────────────────────────────────┘
                                      ↓
                    [GraphData에 ChunkID 연결]
                                      ↓
                    [Neo4jRepository.AddGraph() 호출]
                                      ↓
                    ┌─────────────────────────────────┐
                    │ Neo4j에 저장                    │
                    │ - Node 생성/병합 (apoc.merge)   │
                    │ - Relationship 생성/병합         │
                    │ - Chunks 배열 업데이트           │
                    └─────────────────────────────────┘
```

---

## 2. 주요 컴포넌트

### 2.1 서비스 레이어

| 컴포넌트 | 위치 | 역할 |
|---------|------|------|
| `ChunkExtractService` | `internal/application/service/extract.go` | Chunk에서 Entity/Relation 추출 작업 처리 |
| `Extractor` | `internal/application/service/chat_pipline/extract_entity.go` | LLM을 사용한 Entity/Relation 추출 |
| `QAPromptGenerator` | `internal/application/service/chat_pipline/extract_entity.go` | LLM용 Prompt 생성 |
| `Formater` | `internal/application/service/chat_pipline/extract_entity.go` | LLM 응답 파싱 및 GraphData 변환 |

### 2.2 저장소 레이어

| 컴포넌트 | 위치 | 역할 |
|---------|------|------|
| `Neo4jRepository` | `internal/application/repository/retriever/neo4j/repository.go` | Neo4j에 그래프 데이터 저장/조회 |
| `RetrieveGraphRepository` | `internal/types/interfaces/` | 그래프 저장소 인터페이스 |

### 2.3 데이터 타입

| 타입 | 위치 | 설명 |
|------|------|------|
| `GraphData` | `internal/types/extract_graph.go` | Node와 Relation을 포함하는 그래프 데이터 |
| `GraphNode` | `internal/types/extract_graph.go` | 그래프 노드 (Entity) |
| `GraphRelation` | `internal/types/extract_graph.go` | 그래프 관계 (Relationship) |
| `NameSpace` | `internal/types/extract_graph.go` | KnowledgeBase와 Knowledge를 식별하는 네임스페이스 |

---

## 3. 파이프라인 단계별 상세 설명

### 3.1 단계 1: Chunk 생성 및 Extract Task 등록

**위치**: `internal/application/service/knowledge.go` (라인 1375-1384)

```go
// processChunks() 함수 내에서
if kb.ExtractConfig != nil && kb.ExtractConfig.Enabled {
    for _, chunk := range textChunks {
        err := NewChunkExtractTask(ctx, s.task, chunk.TenantID, chunk.ID, kb.SummaryModelID)
        if err != nil {
            logger.GetLogger(ctx).WithField("error", err).Errorf("processChunks create chunk extract task failed")
        }
    }
}
```

**조건**:
- `ExtractConfig`가 설정되어 있어야 함
- `ExtractConfig.Enabled == true`여야 함
- Neo4j가 활성화되어 있어야 함 (`NEO4J_ENABLE=true`)

**작업 등록**:
- Task Type: `TypeChunkExtract` (`"chunk:extract"`)
- Payload: `ExtractChunkPayload` (TenantID, ChunkID, ModelID)
- 최대 재시도: 3회

### 3.2 단계 2: Extract Task 처리 시작

**위치**: `internal/application/service/extract.go` (라인 169-234)

**처리 순서**:

1. **Payload 파싱**
   ```go
   var p types.ExtractChunkPayload
   json.Unmarshal(t.Payload(), &p)
   ```

2. **Chunk 조회**
   ```go
   chunk, err := s.chunkRepo.GetChunkByID(ctx, p.TenantID, p.ChunkID)
   ```

3. **KnowledgeBase 조회 및 ExtractConfig 검증**
   ```go
   kb, err := s.knowledgeBaseRepo.GetKnowledgeBaseByID(ctx, chunk.KnowledgeBaseID)
   if kb.ExtractConfig == nil {
       return err // ExtractConfig가 없으면 실패
   }
   ```

4. **Chat Model 조회**
   ```go
   chatModel, err := s.modelService.GetChatModel(ctx, p.ModelID)
   ```

5. **Prompt Template 구성**
   ```go
   template := &types.PromptTemplateStructured{
       Description: s.template.Description,
       Tags:        kb.ExtractConfig.Tags,
       Examples: []types.GraphData{
           {
               Text:     kb.ExtractConfig.Text,
               Node:     kb.ExtractConfig.Nodes,
               Relation: kb.ExtractConfig.Relations,
           },
       },
   }
   ```

### 3.3 단계 3: Entity/Relation 추출

**위치**: `internal/application/service/chat_pipline/extract_entity.go`

**Extractor.Extract() 메서드**:

```go
func (e *Extractor) Extract(ctx context.Context, content string) (*types.GraphData, error) {
    generator := NewQAPromptGenerator(e.formater, e.template)
    chatResponse, err := e.chat.Chat(ctx, generator.Render(ctx, content), e.chatOpt)
    graph, err := e.formater.ParseGraph(ctx, chatResponse.Content)
    return graph, nil
}
```

**처리 과정**:

1. **Prompt 생성**: `QAPromptGenerator`가 System/User 메시지 생성
2. **LLM 호출**: Chat Model을 통해 Entity/Relation 추출
3. **응답 파싱**: `Formater.ParseGraph()`로 JSON 응답을 `GraphData`로 변환

### 3.4 단계 4: GraphData에 ChunkID 연결

**위치**: `internal/application/service/extract.go` (라인 223-225)

```go
for _, node := range graph.Node {
    node.Chunks = []string{chunk.ID}
}
```

각 Node에 해당 Chunk의 ID를 연결하여 나중에 해당 Entity가 어떤 Chunk에서 추출되었는지 추적 가능하게 함.

### 3.5 단계 5: Neo4j에 저장

**위치**: `internal/application/service/extract.go` (라인 226-232)

```go
if err = s.graphEngine.AddGraph(ctx,
    types.NameSpace{
        KnowledgeBase: chunk.KnowledgeBaseID,
        Knowledge: chunk.KnowledgeID,
    },
    []*types.GraphData{graph},
); err != nil {
    logger.Errorf(ctx, "failed to add graph: %v", err)
    return err
}
```

**Neo4j 저장 과정**은 `graphdb_storage_process.md`에서 상세히 설명합니다.

---

## 4. 설정 요구사항

### 4.1 환경 변수

```bash
NEO4J_ENABLE=true
NEO4J_URI=bolt://neo4j:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=password
```

### 4.2 KnowledgeBase 설정

KnowledgeBase에 `ExtractConfig`가 설정되어 있어야 합니다:

```json
{
  "extract_config": {
    "enabled": true,
    "tags": ["관계타입1", "관계타입2"],
    "text": "예제 텍스트",
    "nodes": [
      {
        "name": "엔티티명",
        "attributes": ["속성1", "속성2"]
      }
    ],
    "relations": [
      {
        "node1": "엔티티1",
        "node2": "엔티티2",
        "type": "관계타입"
      }
    ]
  }
}
```

---

## 5. 에러 처리

### 5.1 주요 에러 케이스

1. **Neo4j 비활성화**: `NEO4J_ENABLE != "true"` → Task 생성 스킵
2. **ExtractConfig 없음**: KnowledgeBase에 ExtractConfig가 없으면 실패
3. **Chunk 조회 실패**: Chunk가 삭제되었거나 존재하지 않으면 실패
4. **LLM 호출 실패**: Chat Model 호출 실패 시 에러 반환
5. **Neo4j 저장 실패**: Neo4j 연결 또는 저장 실패 시 에러 반환

### 5.2 재시도 메커니즘

- Task 최대 재시도: 3회
- 재시도는 asynq가 자동으로 처리

---

## 6. 성능 고려사항

### 6.1 비동기 처리

- Chunk Extract 작업은 비동기로 처리되어 메인 파이프라인을 블로킹하지 않음
- 각 Chunk마다 독립적인 Task가 생성되어 병렬 처리 가능

### 6.2 리소스 사용

- LLM 호출: 각 Chunk마다 1회 LLM 호출
- Neo4j 쓰기: 각 Chunk마다 1회 쓰기 트랜잭션
- 메모리: GraphData는 메모리에 임시 저장 후 Neo4j에 저장

---

## 7. 관련 문서

- [GraphDB 추출 프로세스 상세](./graphdb_extraction_process.md)
- [GraphDB 저장 프로세스 상세](./graphdb_storage_process.md)
- [GraphDB 데이터 구조](./graphdb_data_structures.md)
- [Knowledge Graph 설정](./开启知识图谱功能.md)
