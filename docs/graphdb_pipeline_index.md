# GraphDB 파이프라인 문서 인덱스

## 개요

이 문서는 GraphDB(Neo4j)에 저장되는 파이프라인에 대한 상세 분석 문서들의 인덱스입니다.

---

## 문서 목록

### 1. [GraphDB 파이프라인 개요](./graphdb_pipeline_overview.md)

**내용**:
- 전체 파이프라인 흐름도
- 주요 컴포넌트 소개
- 단계별 상세 설명
- 설정 요구사항
- 에러 처리
- 성능 고려사항

**대상 독자**: 파이프라인 전체 흐름을 이해하고 싶은 개발자

---

### 2. [GraphDB 추출 프로세스 상세](./graphdb_extraction_process.md)

**내용**:
- Entity/Relation 추출 프로세스
- Prompt 생성 (QAPromptGenerator)
- LLM 호출 및 응답 처리
- 응답 파싱 (Formater)
- GraphData 생성
- 예시 및 에러 처리

**대상 독자**: Entity/Relation 추출 로직을 상세히 이해하고 싶은 개발자

---

### 3. [GraphDB 저장 프로세스 상세](./graphdb_storage_process.md)

**내용**:
- Neo4j 저장 프로세스
- Node 저장 (apoc.merge.node)
- Relationship 저장 (apoc.merge.relationship)
- 네임스페이스 관리
- 삭제 프로세스
- 검색 프로세스
- Cypher 쿼리 상세

**대상 독자**: Neo4j 저장 로직을 상세히 이해하고 싶은 개발자

---

### 4. [GraphDB 데이터 구조](./graphdb_data_structures.md)

**내용**:
- GraphData 구조
- GraphNode 구조
- GraphRelation 구조
- NameSpace 구조
- Task Payload 구조
- 데이터 변환 흐름
- JSON 형식 예시

**대상 독자**: 데이터 구조를 이해하고 싶은 개발자

---

## 빠른 시작 가이드

### 파이프라인 전체 흐름 이해하기

1. **[GraphDB 파이프라인 개요](./graphdb_pipeline_overview.md)** 읽기
   - 전체 흐름도 확인
   - 주요 컴포넌트 파악

### 특정 부분 상세 이해하기

2. **추출 로직 이해**: [GraphDB 추출 프로세스 상세](./graphdb_extraction_process.md)
   - LLM을 통한 Entity/Relation 추출 방법
   - Prompt 생성 및 파싱 로직

3. **저장 로직 이해**: [GraphDB 저장 프로세스 상세](./graphdb_storage_process.md)
   - Neo4j 저장 메커니즘
   - Cypher 쿼리 상세

4. **데이터 구조 이해**: [GraphDB 데이터 구조](./graphdb_data_structures.md)
   - 각 타입의 구조 및 용도
   - 데이터 변환 흐름

---

## 주요 개념

### 1. 파이프라인 흐름

```
문서 업로드 → Chunk 생성 → Extract Task 등록 → 
Entity/Relation 추출 → Neo4j 저장
```

### 2. 주요 컴포넌트

- **ChunkExtractService**: Chunk에서 Entity/Relation 추출 작업 처리
- **Extractor**: LLM을 사용한 추출
- **Neo4jRepository**: Neo4j 저장/조회

### 3. 데이터 흐름

```
Chunk.Content → LLM → JSON 응답 → GraphData → Neo4j
```

---

## 관련 문서

- [Knowledge Graph 설정](./开启知识图谱功能.md)
- [Neo4j/Qdrant 설정](./neo4j_qdrant_setup.md)
- [Chunking 파이프라인 상세](./chunking_pipeline_detail.md)

---

## 코드 위치

### 주요 파일

| 파일 | 경로 |
|------|------|
| ChunkExtractService | `internal/application/service/extract.go` |
| Extractor | `internal/application/service/chat_pipline/extract_entity.go` |
| Neo4jRepository | `internal/application/repository/retriever/neo4j/repository.go` |
| GraphData 타입 | `internal/types/extract_graph.go` |
| Task 등록 | `internal/application/service/knowledge.go` (라인 1375-1384) |

---

## 문제 해결

### 파이프라인이 작동하지 않는 경우

1. **환경 변수 확인**: `NEO4J_ENABLE=true`
2. **ExtractConfig 확인**: KnowledgeBase에 ExtractConfig가 설정되어 있는지
3. **Neo4j 연결 확인**: Neo4j 서버가 실행 중인지

### Entity/Relation이 추출되지 않는 경우

1. **LLM 응답 확인**: 로그에서 LLM 응답 확인
2. **Prompt Template 확인**: ExtractConfig의 Examples 확인
3. **파싱 에러 확인**: Formater 파싱 에러 로그 확인

### Neo4j 저장이 실패하는 경우

1. **Neo4j 연결 확인**: Driver 연결 상태 확인
2. **APOC 플러그인 확인**: Neo4j에 APOC 플러그인이 설치되어 있는지
3. **트랜잭션 에러 확인**: Cypher 쿼리 에러 로그 확인

---

## 업데이트 이력

- 2024-01-XX: 초기 문서 작성
