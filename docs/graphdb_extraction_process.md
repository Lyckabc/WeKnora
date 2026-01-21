# GraphDB 추출 프로세스 상세

## 개요

이 문서는 Chunk에서 Entity와 Relation을 추출하는 상세한 프로세스를 설명합니다.

---

## 1. 추출 프로세스 개요

```
[Chunk Content]
    ↓
[QAPromptGenerator]
    ├── System Prompt 생성 (Description + Examples)
    └── User Prompt 생성 (Chunk Content)
    ↓
[Chat Model 호출]
    ├── Temperature: 0.3
    ├── MaxTokens: 4096
    └── Thinking: false
    ↓
[LLM JSON 응답]
    ↓
[Formater.ParseGraph()]
    ├── JSON 파싱
    ├── Node 추출
    ├── Relation 추출
    └── Graph 재구성
    ↓
[GraphData 객체]
```

---

## 2. Prompt 생성 (QAPromptGenerator)

### 2.1 QAPromptGenerator 구조

**위치**: `internal/application/service/chat_pipline/extract_entity.go` (라인 218-291)

```go
type QAPromptGenerator struct {
    Formater        *Formater
    Template        *types.PromptTemplateStructured
    ExamplesHeading string  // "# Examples"
    QuestionHeading string  // "# Question"
    QuestionPrefix  string // "Q: "
    AnswerPrefix    string // "A: "
}
```

### 2.2 System Prompt 생성

**메서드**: `System(ctx context.Context) string`

**구성 요소**:

1. **Description**: ExtractConfig의 Description
   - Tags가 있으면: `fmt.Sprintf(description, tags_json)`
   - Tags가 없으면: Description 그대로 사용

2. **Examples**: ExtractConfig의 Examples
   ```
   # Examples
   Q: {example.Text}
   A: {formatted_extraction}
   
   Q: {example.Text}
   A: {formatted_extraction}
   ...
   ```

**예시**:

```
당신은 지식 그래프 추출 전문가입니다. 다음 태그의 관계를 추출하세요: ["작성", "소속", "관련"]

# Examples
Q: 김철수는 삼성전자에서 근무하며, AI 기술에 대한 논문을 작성했습니다.
A: ```json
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
    "entity": "AI 기술",
    "entity_attributes": ["기술"]
  },
  {
    "entity1": "김철수",
    "entity2": "삼성전자",
    "relation": "소속"
  },
  {
    "entity1": "김철수",
    "entity2": "AI 기술",
    "relation": "작성"
  }
]
```
```

### 2.3 User Prompt 생성

**메서드**: `User(ctx context.Context, question string) string`

**형식**:

```
# Question
Q: {chunk_content}
A:
```

LLM이 `A:` 다음에 JSON 형식으로 Entity와 Relation을 출력하도록 유도합니다.

### 2.4 Render 메서드

**메서드**: `Render(ctx context.Context, question string) []chat.Message`

```go
return []chat.Message{
    {
        Role:    "system",
        Content: qa.System(ctx),
    },
    {
        Role:    "user",
        Content: qa.User(ctx, question),
    },
}
```

---

## 3. LLM 호출

### 3.1 Extractor 구조

**위치**: `internal/application/service/chat_pipline/extract_entity.go` (라인 152-198)

```go
type Extractor struct {
    chat     chat.Chat
    formater *Formater
    template *types.PromptTemplateStructured
    chatOpt  *chat.ChatOptions
}
```

### 3.2 Chat Options

```go
chatOpt: &chat.ChatOptions{
    Temperature: 0.3,  // 낮은 온도로 일관된 결과
    MaxTokens:   4096, // 충분한 토큰 수
    Thinking:    &think, // false
}
```

### 3.3 Extract 메서드

```go
func (e *Extractor) Extract(ctx context.Context, content string) (*types.GraphData, error) {
    generator := NewQAPromptGenerator(e.formater, e.template)
    chatResponse, err := e.chat.Chat(ctx, generator.Render(ctx, content), e.chatOpt)
    if err != nil {
        return nil, err
    }
    graph, err := e.formater.ParseGraph(ctx, chatResponse.Content)
    if err != nil {
        return nil, err
    }
    return graph, nil
}
```

---

## 4. 응답 파싱 (Formater)

### 4.1 Formater 구조

**위치**: `internal/application/service/chat_pipline/extract_entity.go` (라인 315-338)

```go
type Formater struct {
    attributeSuffix string // "_attributes"
    formatType      FormatType // "json"
    useFences       bool // true
    nodePrefix      string // "entity"
    relationSource  string // "entity1"
    relationTarget  string // "entity2"
    relationPrefix  string // "relation"
}
```

### 4.2 ParseGraph 메서드

**위치**: `internal/application/service/chat_pipline/extract_entity.go` (라인 417-463)

**처리 단계**:

1. **parseOutput()**: JSON 문자열 파싱
   ```go
   matchData, err := f.parseOutput(ctx, text)
   ```

2. **Node 추출**: `entity` 키가 있는 항목
   ```go
   case group[f.nodePrefix] != nil:
       attributes := make([]string, 0)
       if attr, ok := group[attributesKey].([]interface{}); ok {
           for _, v := range attr {
               attributes = append(attributes, fmt.Sprintf("%v", v))
           }
       }
       nodes = append(nodes, &types.GraphNode{
           Name:       fmt.Sprintf("%v", group[f.nodePrefix]),
           Attributes: attributes,
       })
   ```

3. **Relation 추출**: `entity1`, `entity2`, `relation` 키가 있는 항목
   ```go
   case group[f.relationSource] != nil && group[f.relationTarget] != nil:
       relations = append(relations, &types.GraphRelation{
           Node1: fmt.Sprintf("%v", group[f.relationSource]),
           Node2: fmt.Sprintf("%v", group[f.relationTarget]),
           Type:  fmt.Sprintf("%v", group[f.relationPrefix]),
       })
   ```

4. **Graph 재구성**: `rebuildGraph()` 호출

### 4.3 parseOutput 메서드

**위치**: `internal/application/service/chat_pipline/extract_entity.go` (라인 375-415)

**처리 과정**:

1. **Fence 추출**: Code fence (```json ... ```)에서 내용 추출
   ```go
   content := f.extractContent(ctx, text)
   ```

2. **JSON 파싱**:
   ```go
   err = json.Unmarshal([]byte(content), &parsed)
   ```

3. **형식 정규화**: Map 또는 List를 List로 변환
   ```go
   if parsedMap, ok := parsed.(map[string]interface{}); ok {
       items = []interface{}{parsedMap}
   } else if parsedList, ok := parsed.([]interface{}); ok {
       items = parsedList
   }
   ```

4. **Map 리스트로 변환**:
   ```go
   itemsList := make([]map[string]interface{}, 0)
   for _, item := range items {
       if itemMap, ok := item.(map[string]interface{}); ok {
           itemsList = append(itemsList, itemMap)
       }
   }
   ```

### 4.4 extractContent 메서드

**위치**: `internal/application/service/chat_pipline/extract_entity.go` (라인 512-549)

**처리 로직**:

1. **Fence 검색**: 정규식으로 code fence 찾기
   ```go
   matches := _FENCE_RE.FindAllStringSubmatch(text, -1)
   ```

2. **언어 태그 검증**: `json` 태그가 있는 fence 우선 선택
   ```go
   if f.isValidLanguageTag(lang, validTags) {
       candidates = append(candidates, body)
   }
   ```

3. **후보 선택**:
   - 후보 1개: 해당 후보 사용
   - 후보 여러 개: 첫 번째 후보 사용 (경고 로그)
   - 매치 1개: 언어 태그 없어도 사용
   - 매치 여러 개: 첫 번째 매치 사용 (경고 로그)
   - 매치 없음: 전체 텍스트 사용 (경고 로그)

### 4.5 rebuildGraph 메서드

**위치**: `internal/application/service/chat_pipline/extract_entity.go` (라인 465-510)

**처리 과정**:

1. **중복 Node 제거**: 같은 이름의 Node가 있으면 Attributes 병합
   ```go
   if prenode, ok := nodeMap[node.Name]; ok {
       // Attributes 병합
       node.Attributes = append(node.Attributes, prenode.Attributes...)
       continue
   }
   ```

2. **자기 참조 Relation 제거**: `Node1 == Node2`인 Relation 제거
   ```go
   if relation.Node1 == relation.Node2 {
       continue
   }
   ```

3. **누락된 Node 추가**: Relation에 참조되지만 Node 리스트에 없는 경우 추가
   ```go
   if _, ok := nodeMap[relation.Node1]; !ok {
       node := &types.GraphNode{Name: relation.Node1}
       nodes = append(nodes, node)
       nodeMap[relation.Node1] = node
   }
   ```

---

## 5. 예시: 전체 추출 과정

### 5.1 입력 Chunk

```
"김철수는 삼성전자에서 근무하며, AI 기술에 대한 논문을 작성했습니다. 
이 논문은 2023년에 발표되었고, 딥러닝과 머신러닝에 관련된 내용을 다룹니다."
```

### 5.2 LLM 응답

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
    "entity": "AI 기술",
    "entity_attributes": ["기술"]
  },
  {
    "entity": "논문",
    "entity_attributes": ["문서"]
  },
  {
    "entity1": "김철수",
    "entity2": "삼성전자",
    "relation": "소속"
  },
  {
    "entity1": "김철수",
    "entity2": "논문",
    "relation": "작성"
  },
  {
    "entity1": "논문",
    "entity2": "AI 기술",
    "relation": "관련"
  }
]
```

### 5.3 파싱 결과 (GraphData)

```go
&types.GraphData{
    Node: []*types.GraphNode{
        {Name: "김철수", Attributes: ["인물"]},
        {Name: "삼성전자", Attributes: ["기업"]},
        {Name: "AI 기술", Attributes: ["기술"]},
        {Name: "논문", Attributes: ["문서"]},
    },
    Relation: []*types.GraphRelation{
        {Node1: "김철수", Node2: "삼성전자", Type: "소속"},
        {Node1: "김철수", Node2: "논문", Type: "작성"},
        {Node1: "논문", Node2: "AI 기술", Type: "관련"},
    },
}
```

### 5.4 ChunkID 연결 후

```go
// 각 Node에 ChunkID 추가
for _, node := range graph.Node {
    node.Chunks = []string{"chunk-uuid-123"}
}
```

---

## 6. 에러 처리

### 6.1 주요 에러 케이스

1. **빈 응답**: LLM이 아무것도 반환하지 않음
   ```go
   if len(matchData) == 0 {
       return &types.GraphData{}, nil // 빈 그래프 반환
   }
   ```

2. **JSON 파싱 실패**: 잘못된 JSON 형식
   ```go
   if err != nil {
       return nil, fmt.Errorf("failed to parse JSON content: %s", err.Error())
   }
   ```

3. **형식 오류**: 예상한 형식이 아님
   ```go
   if parsedMap, ok := parsed.(map[string]interface{}); !ok {
       return nil, fmt.Errorf("expected list or dict, got %T", parsed)
   }
   ```

### 6.2 경고 처리

- 중복 Node: Attributes 병합 (경고 로그)
- 자기 참조 Relation: 제거 (정보 로그)
- 누락된 Node: 자동 추가 (정보 로그)
- 여러 Code Fence: 첫 번째 사용 (경고 로그)

---

## 7. 성능 최적화

### 7.1 Prompt 최적화

- Examples는 최소한으로 유지 (토큰 수 절약)
- Description은 간결하게 작성

### 7.2 파싱 최적화

- 정규식은 한 번만 컴파일 (`_FENCE_RE`)
- Map 기반 중복 제거로 O(n) 시간 복잡도

### 7.3 메모리 최적화

- GraphData는 임시로만 메모리에 보관
- 파싱 후 즉시 Neo4j에 저장

---

## 8. 관련 문서

- [GraphDB 파이프라인 개요](./graphdb_pipeline_overview.md)
- [GraphDB 저장 프로세스 상세](./graphdb_storage_process.md)
- [GraphDB 데이터 구조](./graphdb_data_structures.md)
