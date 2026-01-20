# Neo4j와 Qdrant 설정 가이드

이 문서는 WeKnora에서 embedding과 chunking 작업 시 Neo4j와 Qdrant를 사용하여 데이터를 저장하기 위한 설정 방법을 설명합니다.

## 개요

- **Neo4j**: GraphRAG 기능을 위한 지식 그래프 저장소 (엔티티와 관계 저장)
- **Qdrant**: 벡터 임베딩 저장소 (chunk의 embedding 벡터 저장)
- **RETRIEVE_DRIVER**: 사용할 retriever engine을 지정하는 환경변수

---

## 1. Qdrant 설정 (벡터 임베딩 저장)

### 1.1 Qdrant 서비스 시작

#### Docker Compose 사용 시

`docker-compose.yml` 파일에 Qdrant 서비스가 이미 정의되어 있습니다:

```yaml
qdrant:
  image: qdrant/qdrant:v1.16.2
  container_name: WeKnora-qdrant
  ports:
    - "${QDRANT_REST_PORT:-6333}:6333"
    - "${QDRANT_PORT:-6334}:6334"
  volumes:
    - qdrant_data:/qdrant/storage
  networks:
    cicd_macvlan:
      ipv4_address: 192.168.0.108
  restart: unless-stopped
  profiles:
    - qdrant
    - full
```

Qdrant 서비스를 시작하려면:

```bash
# Qdrant만 시작
docker-compose --profile qdrant up -d

# 또는 full 프로필로 모든 서비스 시작
docker-compose --profile full up -d
```

### 1.2 환경변수 설정

#### `.env` 파일 또는 `docker-compose.yml`의 `app` 서비스 환경변수

```bash
# Qdrant 연결 설정
QDRANT_HOST=qdrant                    # Docker Compose 사용 시: qdrant, 외부 서버 사용 시: IP 주소 또는 호스트명
QDRANT_PORT=6334                      # 기본값: 6334 (gRPC 포트)
QDRANT_COLLECTION=weknora_embeddings  # 기본 컬렉션 이름 (선택사항, 기본값: weknora_embeddings)
QDRANT_API_KEY=                       # API 키 (선택사항, 인증이 필요한 경우)
QDRANT_USE_TLS=false                  # TLS 사용 여부 (기본값: false)

# Retriever Engine 설정 (중요!)
RETRIEVE_DRIVER=qdrant                # Qdrant를 사용하려면 반드시 설정 필요
```

#### 설정 위치

1. **Docker Compose 환경변수**: `docker-compose.yml`의 `app` 서비스 `environment` 섹션
   - 파일: `docker-compose.yml` (라인 69-73)
   - 예시:
     ```yaml
     environment:
       - QDRANT_HOST=${QDRANT_HOST:-192.168.0.108}
       - QDRANT_PORT=${QDRANT_PORT:-6334}
       - QDRANT_COLLECTION=${QDRANT_COLLECTION:-weknora_embeddings}
       - QDRANT_API_KEY=${QDRANT_API_KEY:-}
       - QDRANT_USE_TLS=${QDRANT_USE_TLS:-false}
       - RETRIEVE_DRIVER=${RETRIEVE_DRIVER:-}
     ```

2. **Helm Chart**: `helm/values.yaml`의 `app.env` 섹션
   - 파일: `helm/values.yaml` (라인 92)
   - 예시:
     ```yaml
     app:
       env:
         RETRIEVE_DRIVER: qdrant
     ```

### 1.3 코드에서의 Qdrant 초기화

**파일**: `internal/container/container.go` (라인 481-527)

```go
if slices.Contains(retrieveDriver, "qdrant") {
    qdrantHost := os.Getenv("QDRANT_HOST")
    if qdrantHost == "" {
        qdrantHost = "localhost"
    }

    qdrantPort := 6334 // Default port
    if portStr := os.Getenv("QDRANT_PORT"); portStr != "" {
        if port, err := strconv.Atoi(portStr); err == nil {
            qdrantPort = port
        }
    }

    qdrantAPIKey := os.Getenv("QDRANT_API_KEY")
    qdrantUseTLS := false
    if useTLSStr := os.Getenv("QDRANT_USE_TLS"); useTLSStr != "" {
        useTLSLower := strings.ToLower(strings.TrimSpace(useTLSStr))
        qdrantUseTLS = useTLSLower != "false" && useTLSLower != "0"
    }

    client, err := qdrant.NewClient(&qdrant.Config{
        Host:   qdrantHost,
        Port:   qdrantPort,
        APIKey: qdrantAPIKey,
        UseTLS: qdrantUseTLS,
    })
    // ... Qdrant repository 등록
}
```

### 1.4 Qdrant Collection 자동 생성

**파일**: `internal/application/repository/retriever/qdrant/repository.go`

- Qdrant는 embedding 차원(dimension)별로 컬렉션을 자동 생성합니다
- 컬렉션 이름 형식: `{QDRANT_COLLECTION}_{dimension}` (예: `weknora_embeddings_768`)
- 컬렉션은 `ensureCollection()` 메서드에서 자동으로 생성됩니다 (라인 59-113)
- 벡터 거리 측정 방식: Cosine Distance
- 인덱스 필드: `chunk_id`, `knowledge_id`, `knowledge_base_id`, `source_id`, `is_enabled`, `content`

---

## 2. Neo4j 설정 (지식 그래프 저장)

### 2.1 Neo4j 서비스 시작

#### Docker Compose 사용 시

`docker-compose.yml` 파일에 Neo4j 서비스가 이미 정의되어 있습니다:

```yaml
neo4j:
  image: neo4j:2025.10.1
  container_name: WeKnora-neo4j
  volumes:
    - neo4j-data:/data
  environment:
    - NEO4J_AUTH=${NEO4J_USERNAME:-neo4j}/${NEO4J_PASSWORD:-password}
    - NEO4J_apoc_export_file_enabled=true
    - NEO4J_apoc_import_file_enabled=true
    - NEO4J_apoc_import_file_use__neo4j__config=true
    - NEO4JLABS_PLUGINS=["apoc"]
  ports:
    - "7474:7474"  # HTTP 포트
    - "7687:7687"  # Bolt 포트
  restart: always
  networks:
    cicd_macvlan:
      ipv4_address: 192.168.0.107
  profiles:
    - neo4j
    - full
```

Neo4j 서비스를 시작하려면:

```bash
# Neo4j만 시작
docker-compose --profile neo4j up -d

# 또는 full 프로필로 모든 서비스 시작
docker-compose --profile full up -d
```

### 2.2 환경변수 설정

#### `.env` 파일 또는 `docker-compose.yml`의 `app` 서비스 환경변수

```bash
# Neo4j 활성화 (필수)
NEO4J_ENABLE=true                      # Neo4j 사용 여부 (true로 설정해야 함)

# Neo4j 연결 설정
NEO4J_URI=bolt://neo4j:7687           # Docker Compose 사용 시: bolt://neo4j:7687
                                      # 외부 서버 사용 시: bolt://IP:7687 또는 bolt://hostname:7687
NEO4J_USERNAME=neo4j                   # Neo4j 사용자명 (기본값: neo4j)
NEO4J_PASSWORD=your_strong_password    # Neo4j 비밀번호 (필수)

# GraphRAG 기능 활성화 (선택사항, Neo4j와 함께 사용)
ENABLE_GRAPH_RAG=true                  # GraphRAG 기능 활성화
```

#### 설정 위치

1. **Docker Compose 환경변수**: `docker-compose.yml`의 `app` 서비스 `environment` 섹션
   - 파일: `docker-compose.yml` (라인 88-92)
   - 예시:
     ```yaml
     environment:
       - ENABLE_GRAPH_RAG=${ENABLE_GRAPH_RAG:-}
       - NEO4J_ENABLE=${NEO4J_ENABLE:-}
       - NEO4J_URI=${NEO4J_URI:-bolt://192.168.0.107:7687}
       - NEO4J_USERNAME=${NEO4J_USERNAME:-neo4j}
       - NEO4J_PASSWORD=${NEO4J_PASSWORD:-password}
     ```

2. **Helm Chart**: `helm/templates/app.yaml`의 환경변수 섹션
   - 파일: `helm/templates/app.yaml` (라인 116-132)
   - 예시:
     ```yaml
     - name: ENABLE_GRAPH_RAG
       value: {{ .Values.app.env.ENABLE_GRAPH_RAG | quote }}
     {{- if .Values.neo4j.enabled }}
     - name: NEO4J_URI
       value: "bolt://neo4j:7687"
     - name: NEO4J_USERNAME
       valueFrom:
         secretKeyRef:
           name: {{ include "weknora.secretName" . }}
           key: NEO4J_USERNAME
     - name: NEO4J_PASSWORD
       valueFrom:
         secretKeyRef:
           name: {{ include "weknora.secretName" . }}
           key: NEO4J_PASSWORD
     {{- end }}
     ```

### 2.3 코드에서의 Neo4j 초기화

**파일**: `internal/container/container.go` (라인 595-634)

```go
func initNeo4jClient() (neo4j.Driver, error) {
    ctx := context.Background()
    if strings.ToLower(os.Getenv("NEO4J_ENABLE")) != "true" {
        logger.Debugf(ctx, "NOT SUPPORT RETRIEVE GRAPH")
        return nil, nil
    }
    uri := os.Getenv("NEO4J_URI")
    username := os.Getenv("NEO4J_USERNAME")
    password := os.Getenv("NEO4J_PASSWORD")

    // 최대 30회 재시도 (각 2초 간격)
    // ... Neo4j 드라이버 생성 및 인증 확인
}
```

### 2.4 Neo4j를 통한 그래프 데이터 저장

**파일**: `internal/application/repository/retriever/neo4j/repository.go`

- Neo4j는 chunk에서 추출된 엔티티(Entity)와 관계(Relationship)를 저장합니다
- `AddGraph()` 메서드를 통해 그래프 데이터를 저장합니다 (라인 46-57)
- APOC 플러그인을 사용하여 노드와 관계를 병합합니다
- 노드 레이블 형식: `ENTITY{namespace}` (예: `ENTITYKnowledgeBase:ENTITYKnowledge`)
- 각 노드는 `name`, `kg`(knowledge_id), `chunks`, `attributes` 속성을 가집니다

---

## 3. RETRIEVE_DRIVER 설정

### 3.1 RETRIEVE_DRIVER란?

`RETRIEVE_DRIVER`는 사용할 retriever engine을 지정하는 환경변수입니다. 여러 engine을 쉼표로 구분하여 지정할 수 있습니다.

### 3.2 지원되는 Driver

**파일**: `internal/types/tenant.go` (라인 13-30)

```go
var retrieverEngineMapping = map[string][]RetrieverEngineParams{
    "postgres": {
        {RetrieverType: KeywordsRetrieverType, RetrieverEngineType: PostgresRetrieverEngineType},
        {RetrieverType: VectorRetrieverType, RetrieverEngineType: PostgresRetrieverEngineType},
    },
    "elasticsearch_v7": {
        {RetrieverType: KeywordsRetrieverType, RetrieverEngineType: ElasticsearchRetrieverEngineType},
    },
    "elasticsearch_v8": {
        {RetrieverType: KeywordsRetrieverType, RetrieverEngineType: ElasticsearchRetrieverEngineType},
        {RetrieverType: VectorRetrieverType, RetrieverEngineType: ElasticsearchRetrieverEngineType},
    },
    "qdrant": {
        {RetrieverType: KeywordsRetrieverType, RetrieverEngineType: QdrantRetrieverEngineType},
        {RetrieverType: VectorRetrieverType, RetrieverEngineType: QdrantRetrieverEngineType},
    },
}
```

### 3.3 설정 방법

#### Qdrant만 사용하는 경우

```bash
RETRIEVE_DRIVER=qdrant
```

#### 여러 Engine을 함께 사용하는 경우

```bash
# Qdrant와 Postgres를 함께 사용
RETRIEVE_DRIVER=qdrant,postgres

# Qdrant와 Elasticsearch v8을 함께 사용
RETRIEVE_DRIVER=qdrant,elasticsearch_v8
```

### 3.4 설정 위치

1. **Docker Compose**: `docker-compose.yml`의 `app` 서비스 환경변수
   - 파일: `docker-compose.yml` (라인 64)
   - 예시:
     ```yaml
     environment:
       - RETRIEVE_DRIVER=${RETRIEVE_DRIVER:-}
     ```

2. **Helm Chart**: `helm/values.yaml`의 `app.env` 섹션
   - 파일: `helm/values.yaml` (라인 92)
   - 예시:
     ```yaml
     app:
       env:
         RETRIEVE_DRIVER: qdrant
     ```

3. **환경변수 파일**: `.env` 파일
   - 예시:
     ```bash
     RETRIEVE_DRIVER=qdrant
     ```

### 3.5 코드에서의 사용

**파일**: `internal/container/container.go` (라인 422-528)

`RETRIEVE_DRIVER` 환경변수는 `initRetrieveEngineRegistry()` 함수에서 파싱되어 각 retriever engine을 등록하는 데 사용됩니다:

```go
retrieveDriver := strings.Split(os.Getenv("RETRIEVE_DRIVER"), ",")

if slices.Contains(retrieveDriver, "qdrant") {
    // Qdrant client 초기화 및 등록
}
```

---

## 4. 전체 설정 예시

### 4.1 Qdrant만 사용하는 경우

#### `.env` 파일

```bash
# Qdrant 설정
QDRANT_HOST=qdrant
QDRANT_PORT=6334
QDRANT_COLLECTION=weknora_embeddings
RETRIEVE_DRIVER=qdrant
```

#### `docker-compose.yml`에서 Qdrant 서비스 시작

```bash
docker-compose --profile qdrant up -d
```

### 4.2 Neo4j와 Qdrant를 함께 사용하는 경우

#### `.env` 파일

```bash
# Qdrant 설정
QDRANT_HOST=qdrant
QDRANT_PORT=6334
QDRANT_COLLECTION=weknora_embeddings
RETRIEVE_DRIVER=qdrant

# Neo4j 설정
NEO4J_ENABLE=true
NEO4J_URI=bolt://neo4j:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=your_strong_password
ENABLE_GRAPH_RAG=true
```

#### `docker-compose.yml`에서 서비스 시작

```bash
# Neo4j와 Qdrant 모두 시작
docker-compose --profile neo4j --profile qdrant up -d

# 또는 full 프로필로 모든 서비스 시작
docker-compose --profile full up -d
```

### 4.3 Qdrant와 Postgres를 함께 사용하는 경우

#### `.env` 파일

```bash
# Qdrant 설정
QDRANT_HOST=qdrant
QDRANT_PORT=6334
RETRIEVE_DRIVER=qdrant,postgres
```

이 경우 Qdrant와 Postgres 모두에서 embedding이 저장됩니다.

---

## 5. 데이터 저장 흐름

### 5.1 Chunking 및 Embedding 저장 흐름

**파일**: `internal/application/service/knowledge.go`의 `processChunks()` 메서드 (라인 1025-1442)

1. **Chunk 생성**: `processChunks()`에서 chunk 객체 생성 (라인 1140-1256)
2. **Chunk 저장**: `chunkService.CreateChunks()`로 PostgreSQL에 chunk 저장 (라인 1331)
3. **Embedding 생성 및 저장**: 
   - `retrieveEngine.BatchIndex()` 호출 (라인 1352)
   - `CompositeRetrieveEngine.BatchIndex()`에서 등록된 모든 engine에 대해 배치 인덱싱 (라인 220-246)
   - Qdrant가 `RETRIEVE_DRIVER`에 포함되어 있으면 Qdrant에 embedding 저장

### 5.2 Graph 데이터 저장 흐름

**파일**: `internal/application/service/extract.go`의 `Handle()` 메서드 (라인 169-234)

1. **Entity/Relation 추출**: LLM을 사용하여 chunk에서 엔티티와 관계 추출 (라인 212)
2. **Graph 저장**: `graphEngine.AddGraph()`로 Neo4j에 그래프 데이터 저장 (라인 226-231)
3. **Neo4j 저장소**: `internal/application/repository/retriever/neo4j/repository.go`의 `AddGraph()` 메서드 사용

---

## 6. 설정 확인 방법

### 6.1 Qdrant 연결 확인

```bash
# Qdrant 컨테이너 상태 확인
docker ps | grep qdrant

# Qdrant REST API 확인 (포트 6333)
curl http://localhost:6333/collections

# Qdrant 컬렉션 목록 확인
curl http://localhost:6333/collections
```

### 6.2 Neo4j 연결 확인

```bash
# Neo4j 컨테이너 상태 확인
docker ps | grep neo4j

# Neo4j 브라우저 접속
# http://localhost:7474
# 사용자명: neo4j
# 비밀번호: .env 파일에 설정한 NEO4J_PASSWORD

# Neo4j 쿼리로 노드 확인
MATCH (n) RETURN n LIMIT 10
```

### 6.3 애플리케이션 로그 확인

```bash
# Qdrant 등록 확인
docker logs WeKnora-app | grep -i qdrant
# 예상 출력: "Register qdrant retrieve engine success"

# Neo4j 연결 확인
docker logs WeKnora-app | grep -i neo4j
# 예상 출력: "Successfully connected to Neo4j"
```

---

## 7. 주의사항

1. **RETRIEVE_DRIVER 필수**: Qdrant를 사용하려면 반드시 `RETRIEVE_DRIVER`에 `qdrant`를 포함해야 합니다.

2. **Neo4j 활성화**: Neo4j를 사용하려면 `NEO4J_ENABLE=true`로 설정해야 합니다. 그렇지 않으면 Neo4j 클라이언트가 초기화되지 않습니다.

3. **GraphRAG 기능**: Neo4j를 사용하려면 Knowledge Base 설정에서 "엔티티 추출" 및 "관계 추출" 기능을 활성화해야 합니다.

4. **네트워크 설정**: Docker Compose를 사용하는 경우, `app` 서비스가 `neo4j`와 `qdrant` 서비스에 접근할 수 있도록 같은 네트워크에 있어야 합니다.

5. **포트 충돌**: Qdrant는 6333(REST), 6334(gRPC) 포트를 사용하고, Neo4j는 7474(HTTP), 7687(Bolt) 포트를 사용합니다. 다른 서비스와 포트가 충돌하지 않는지 확인하세요.

---

## 8. 관련 파일 목록

### 설정 파일
- `docker-compose.yml`: Docker Compose 서비스 정의 및 환경변수
- `helm/values.yaml`: Helm Chart 설정
- `helm/templates/app.yaml`: Helm Chart 애플리케이션 템플릿
- `.env`: 환경변수 파일 (예시)

### 코드 파일
- `internal/container/container.go`: Neo4j 및 Qdrant 클라이언트 초기화
- `internal/application/repository/retriever/qdrant/repository.go`: Qdrant 저장소 구현
- `internal/application/repository/retriever/neo4j/repository.go`: Neo4j 저장소 구현
- `internal/types/tenant.go`: RETRIEVE_DRIVER 매핑 정의
- `internal/application/service/knowledge.go`: Chunking 및 Embedding 처리
- `internal/application/service/extract.go`: Graph 데이터 추출 및 저장

---

## 9. 참고 문서

- [Chunking과 Embedding 작업 클래스 정리](./chunking_embedding_classes.md)
- [Neo4j GraphRAG 기능 가이드](./开启知识图谱功能.md)
- [다른 벡터 데이터베이스 사용하기](./使用其他向量数据库.md)
