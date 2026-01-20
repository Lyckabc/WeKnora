# Embedder 구현체 상세 분석

## 개요

이 문서는 WeKnora 시스템에서 사용하는 다양한 Embedder 구현체들의 상세한 구현 방식을 설명합니다.

---

## 1. Embedder 인터페이스

### 1.1 인터페이스 정의

**위치**: `internal/models/embedding/embedder.go` (라인 13-35)

```go
type Embedder interface {
    // Embed converts text to vector
    Embed(ctx context.Context, text string) ([]float32, error)
    
    // BatchEmbed converts multiple texts to vectors in batch
    BatchEmbed(ctx context.Context, texts []string) ([][]float32, error)
    
    // GetModelName returns the model name
    GetModelName() string
    
    // GetDimensions returns the vector dimensions
    GetDimensions() int
    
    // GetModelID returns the model ID
    GetModelID() string
    
    EmbedderPooler
}

type EmbedderPooler interface {
    BatchEmbedWithPool(ctx context.Context, model Embedder, texts []string) ([][]float32, error)
}
```

### 1.2 주요 메서드

| 메서드 | 설명 |
|--------|------|
| `Embed()` | 단일 텍스트를 벡터로 변환 |
| `BatchEmbed()` | 여러 텍스트를 배치로 벡터 변환 |
| `GetModelName()` | 모델 이름 반환 |
| `GetDimensions()` | 벡터 차원 수 반환 |
| `GetModelID()` | 모델 ID 반환 |
| `BatchEmbedWithPool()` | 고루틴 풀을 사용한 배치 임베딩 |

---

## 2. Embedder 생성

### 2.1 NewEmbedder() - 팩토리 함수

**위치**: `internal/models/embedding/embedder.go` (라인 52-143)

```go
func NewEmbedder(config Config, pooler EmbedderPooler, ollamaService *ollama.OllamaService) (Embedder, error) {
    switch strings.ToLower(string(config.Source)) {
    case string(types.ModelSourceLocal):
        // 로컬 Ollama 서비스
        return NewOllamaEmbedder(
            config.BaseURL,
            config.ModelName,
            config.TruncatePromptTokens,
            config.Dimensions,
            config.ModelID,
            pooler,
            ollamaService,
        )
    
    case string(types.ModelSourceRemote):
        // Provider 감지 또는 설정
        providerName := provider.ProviderName(config.Provider)
        if providerName == "" {
            providerName = provider.DetectProvider(config.BaseURL)
        }
        
        switch providerName {
        case provider.ProviderAliyun:
            // Aliyun DashScope
            isMultimodalModel := strings.Contains(strings.ToLower(config.ModelName), "vision") ||
                strings.Contains(strings.ToLower(config.ModelName), "multimodal")
            
            if isMultimodalModel {
                // 다중 모달 모델: DashScope 전용 API
                return NewAliyunEmbedder(...)
            } else {
                // 텍스트 전용 모델: OpenAI 호환 API
                return NewOpenAIEmbedder(...)
            }
        
        case provider.ProviderVolcengine:
            // Volcengine Ark
            return NewVolcengineEmbedder(...)
        
        case provider.ProviderJina:
            // Jina AI
            return NewJinaEmbedder(...)
        
        default:
            // OpenAI 호환 API
            return NewOpenAIEmbedder(...)
        }
    }
}
```

### 2.2 Config 구조

```go
type Config struct {
    Source               types.ModelSource `json:"source"`        // 로컬/원격
    BaseURL              string            `json:"base_url"`      // API 엔드포인트
    ModelName            string            `json:"model_name"`    // 모델 이름
    APIKey               string            `json:"api_key"`      // API 키
    TruncatePromptTokens int               `json:"truncate_prompt_tokens"` // 토큰 제한
    Dimensions           int               `json:"dimensions"`   // 벡터 차원
    ModelID              string            `json:"model_id"`     // 모델 ID
    Provider             string            `json:"provider"`     // Provider 이름
}
```

---

## 3. OpenAIEmbedder

### 3.1 개요

**위치**: `internal/models/embedding/openai.go`

OpenAI API 호환 인터페이스를 사용하는 Embedder입니다. OpenAI, Aliyun (텍스트 전용), 기타 OpenAI 호환 서비스에서 사용됩니다.

### 3.2 구조체

```go
type OpenAIEmbedder struct {
    apiKey               string
    baseURL              string
    modelName            string
    truncatePromptTokens int
    dimensions           int
    modelID              string
    httpClient           *http.Client
    timeout              time.Duration
    maxRetries           int
    EmbedderPooler
}
```

### 3.3 BatchEmbed() 구현

```go
func (e *OpenAIEmbedder) BatchEmbed(ctx context.Context, texts []string) ([][]float32, error) {
    // 1. 요청 생성
    request := OpenAIEmbedRequest{
        Model:                e.modelName,
        Input:                texts,
        EncodingFormat:       "float",
        TruncatePromptTokens: e.truncatePromptTokens,
    }
    
    jsonData, _ := json.Marshal(request)
    
    // 2. HTTP 요청 (재시도 포함)
    resp, err := e.doRequestWithRetry(ctx, jsonData)
    if err != nil {
        return nil, err
    }
    defer resp.Body.Close()
    
    // 3. 응답 파싱
    var response OpenAIEmbedResponse
    if err := json.NewDecoder(resp.Body).Decode(&response); err != nil {
        return nil, err
    }
    
    // 4. 벡터 추출 및 정렬
    embeddings := make([][]float32, len(texts))
    for _, data := range response.Data {
        embeddings[data.Index] = data.Embedding
    }
    
    return embeddings, nil
}
```

### 3.4 재시도 로직

```go
func (e *OpenAIEmbedder) doRequestWithRetry(ctx context.Context, jsonData []byte) (*http.Response, error) {
    url := e.baseURL + "/embeddings"
    
    for attempt := 0; attempt < e.maxRetries; attempt++ {
        req, _ := http.NewRequestWithContext(ctx, "POST", url, bytes.NewBuffer(jsonData))
        req.Header.Set("Content-Type", "application/json")
        req.Header.Set("Authorization", "Bearer "+e.apiKey)
        
        resp, err := e.httpClient.Do(req)
        if err == nil && resp.StatusCode == http.StatusOK {
            return resp, nil
        }
        
        if resp != nil {
            resp.Body.Close()
        }
        
        // 지수 백오프
        time.Sleep(time.Duration(attempt+1) * 100 * time.Millisecond)
    }
    
    return nil, fmt.Errorf("max retries exceeded")
}
```

### 3.5 특징

- **OpenAI 호환 API**: 표준 OpenAI Embedding API 형식
- **재시도**: 최대 3회 재시도 (지수 백오프)
- **배치 지원**: 여러 텍스트를 한 번에 처리
- **토큰 제한**: `truncatePromptTokens`로 입력 길이 제한

---

## 4. OllamaEmbedder

### 4.1 개요

**위치**: `internal/models/embedding/ollama.go`

로컬 Ollama 서비스를 사용하는 Embedder입니다.

### 4.2 구조체

```go
type OllamaEmbedder struct {
    baseURL              string
    modelName            string
    truncatePromptTokens int
    dimensions           int
    modelID              string
    ollamaService        *ollama.OllamaService
    EmbedderPooler
}
```

### 4.3 BatchEmbed() 구현

```go
func (e *OllamaEmbedder) BatchEmbed(ctx context.Context, texts []string) ([][]float32, error) {
    // Ollama 서비스를 통한 배치 임베딩
    embeddings, err := e.ollamaService.EmbedBatch(ctx, e.modelName, texts)
    if err != nil {
        return nil, err
    }
    
    return embeddings, nil
}
```

### 4.4 특징

- **로컬 실행**: 네트워크 지연 없음
- **Ollama 서비스**: 통합 Ollama 서비스 사용
- **오프라인 지원**: 인터넷 연결 불필요

---

## 5. JinaEmbedder

### 5.1 개요

**위치**: `internal/models/embedding/jina.go`

Jina AI API를 사용하는 Embedder입니다.

### 5.2 특징

- **Jina AI API**: Jina 전용 API 형식
- **다국어 지원**: 다양한 언어 지원
- **고성능**: 최적화된 임베딩 생성

### 5.3 API 차이점

Jina AI는 `truncate` 파라미터를 사용하며, OpenAI의 `truncate_prompt_tokens`와 다릅니다.

```go
type JinaEmbedRequest struct {
    Model     string   `json:"model"`
    Input     []string `json:"input"`
    Truncate  int      `json:"truncate"`  // Jina는 truncate 사용
}
```

---

## 6. AliyunEmbedder

### 6.1 개요

**위치**: `internal/models/embedding/aliyun.go`

Aliyun DashScope API를 사용하는 Embedder입니다.

### 6.2 다중 모달 지원

Aliyun은 두 가지 모델 타입을 지원합니다:

1. **텍스트 전용 모델**: `text-embedding-v1/v2/v3/v4`
   - OpenAI 호환 API 사용
   - BaseURL: `https://dashscope.aliyuncs.com/compatible-mode/v1`

2. **다중 모달 모델**: `tongyi-embedding-vision-*`, `multimodal-embedding-*`
   - DashScope 전용 API 사용
   - BaseURL: `https://dashscope.aliyuncs.com`

### 6.3 모델 감지

```go
isMultimodalModel := strings.Contains(strings.ToLower(config.ModelName), "vision") ||
    strings.Contains(strings.ToLower(config.ModelName), "multimodal")

if isMultimodalModel {
    // DashScope 전용 API
    baseURL := "https://dashscope.aliyuncs.com"
    return NewAliyunEmbedder(...)
} else {
    // OpenAI 호환 API
    baseURL := "https://dashscope.aliyuncs.com/compatible-mode/v1"
    return NewOpenAIEmbedder(...)
}
```

### 6.4 특징

- **다중 모달**: 이미지와 텍스트 모두 지원
- **자동 라우팅**: 모델 이름으로 API 엔드포인트 자동 선택
- **호환성**: OpenAI 호환 모드 지원

---

## 7. VolcengineEmbedder

### 7.1 개요

**위치**: `internal/models/embedding/volcengine.go`

Volcengine Ark API를 사용하는 Embedder입니다.

### 7.2 특징

- **다중 모달**: 이미지와 텍스트 모두 지원
- **Volcengine Ark**: Volcengine의 임베딩 서비스
- **고성능**: 클라우드 최적화된 성능

---

## 8. 공통 기능

### 8.1 Embed() - 단일 텍스트 임베딩

모든 Embedder는 `Embed()` 메서드를 구현하며, 내부적으로 `BatchEmbed()`를 호출합니다:

```go
func (e *OpenAIEmbedder) Embed(ctx context.Context, text string) ([]float32, error) {
    for range 3 {
        embeddings, err := e.BatchEmbed(ctx, []string{text})
        if err != nil {
            return nil, err
        }
        if len(embeddings) > 0 {
            return embeddings[0], nil
        }
    }
    return nil, fmt.Errorf("no embedding returned")
}
```

### 8.2 GetDimensions()

```go
func (e *OpenAIEmbedder) GetDimensions() int {
    return e.dimensions
}
```

### 8.3 GetModelName()

```go
func (e *OpenAIEmbedder) GetModelName() string {
    return e.modelName
}
```

### 8.4 GetModelID()

```go
func (e *OpenAIEmbedder) GetModelID() string {
    return e.modelID
}
```

---

## 9. 에러 처리

### 9.1 네트워크 에러

- **재시도**: 최대 3회 재시도
- **지수 백오프**: 재시도 간격 증가
- **타임아웃**: 60초 타임아웃

### 9.2 API 에러

- **상태 코드 확인**: 200 OK만 성공으로 처리
- **에러 메시지**: API 응답의 에러 메시지 반환
- **로깅**: 상세한 에러 로그 기록

---

## 10. 성능 최적화

### 10.1 배치 처리

- **배치 크기**: API 제한에 따라 조정
- **병렬 처리**: `BatchEmbedWithPool()` 사용

### 10.2 HTTP 클라이언트

- **연결 재사용**: `http.Client` 재사용
- **타임아웃 설정**: 적절한 타임아웃으로 리소스 관리

### 10.3 토큰 제한

- **TruncatePromptTokens**: 입력 길이 제한으로 비용 절감
- **자동 잘림**: API 레벨에서 처리

---

## 11. 사용 예시

### 11.1 Embedder 생성

```go
config := embedding.Config{
    Source:               types.ModelSourceRemote,
    BaseURL:              "https://api.openai.com/v1",
    ModelName:            "text-embedding-3-small",
    APIKey:               "sk-...",
    TruncatePromptTokens: 511,
    Dimensions:           1536,
    ModelID:              "model-123",
    Provider:             "openai",
}

pooler := embedding.NewBatchEmbedder(pool)
embedder, err := embedding.NewEmbedder(config, pooler, nil)
```

### 11.2 단일 텍스트 임베딩

```go
vector, err := embedder.Embed(ctx, "Hello, world!")
```

### 11.3 배치 임베딩

```go
texts := []string{"Text 1", "Text 2", "Text 3"}
vectors, err := embedder.BatchEmbed(ctx, texts)
```

### 11.4 풀을 사용한 배치 임베딩

```go
vectors, err := embedder.BatchEmbedWithPool(ctx, embedder, texts)
```

---

## 12. 참고 자료

- Embedder 인터페이스: `internal/models/embedding/embedder.go`
- OpenAIEmbedder: `internal/models/embedding/openai.go`
- OllamaEmbedder: `internal/models/embedding/ollama.go`
- JinaEmbedder: `internal/models/embedding/jina.go`
- AliyunEmbedder: `internal/models/embedding/aliyun.go`
- VolcengineEmbedder: `internal/models/embedding/volcengine.go`
- 배치 처리: `docs/embedding_batch_processing.md`
