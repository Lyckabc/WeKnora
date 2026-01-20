# uploadDocument 클릭 시 실행 흐름 추적

## Frontend 실행 흐름

### 1. 클릭 이벤트 핸들러
**파일**: `frontend/src/components/menu.vue`
- **라인**: 40
- **메서드**: `@click.stop="handleDocUploadClick"`
- **클래스/컴포넌트**: `menu.vue` (Vue 컴포넌트)

### 2. handleDocUploadClick 함수
**파일**: `frontend/src/components/menu.vue`
- **라인**: 727-732
- **함수명**: `handleDocUploadClick`
- **실행 내용**:
  - `ensureDocKnowledgeBaseReady()` 호출하여 knowledge base 준비 상태 확인
  - `docUploadInput.value?.click()` 호출하여 파일 선택 다이얼로그 열기

### 3. handleDocFileChange 함수
**파일**: `frontend/src/components/menu.vue`
- **라인**: 763-931
- **함수명**: `handleDocFileChange`
- **실행 내용**:
  - 파일 유효성 검증 (`kbFileTypeVerification`)
  - 각 파일에 대해 `uploadKnowledgeFile` API 호출
  - 업로드 진행률 추적 및 이벤트 발송

### 4. uploadKnowledgeFile API 함수
**파일**: `frontend/src/api/knowledge-base/index.ts`
- **라인**: 44-50
- **함수명**: `uploadKnowledgeFile`
- **실행 내용**:
  - FormData 생성 및 파일 데이터 추가
  - `postUpload` 유틸리티 함수를 통해 HTTP POST 요청
  - **엔드포인트**: `/api/v1/knowledge-bases/${kbId}/knowledge/file`

---

## Backend 실행 흐름

### 1. 라우터 등록
**파일**: `internal/router/router.go`
- **라인**: 140-153
- **함수**: `RegisterKnowledgeRoutes`
- **라우트**: `POST /api/v1/knowledge-bases/:id/knowledge/file`
- **핸들러**: `handler.CreateKnowledgeFromFile`

### 2. HTTP 핸들러
**파일**: `internal/handler/knowledge.go`
- **라인**: 103-200
- **메서드**: `KnowledgeHandler.CreateKnowledgeFromFile`
- **클래스**: `KnowledgeHandler` (struct)
- **실행 내용**:
  1. `validateKnowledgeBaseAccess()` - knowledge base 접근 권한 검증
  2. `c.FormFile("file")` - 업로드된 파일 가져오기
  3. 파일 크기 검증 (`secutils.GetMaxFileSize()`)
  4. 커스텀 파일명, 메타데이터, `enable_multimodel`, `tag_id` 파라미터 파싱
  5. `h.kgService.CreateKnowledgeFromFile()` 호출
  6. 중복 파일 에러 처리
  7. JSON 응답 반환

### 3. 서비스 레이어
**파일**: `internal/application/service/knowledge.go`
- **라인**: 144-359
- **메서드**: `knowledgeService.CreateKnowledgeFromFile`
- **클래스**: `knowledgeService` (struct)
- **의존성**:
  - `repo` (interfaces.KnowledgeRepository)
  - `kbService` (interfaces.KnowledgeBaseService)
  - `fileSvc` (interfaces.FileService)
  - `task` (*asynq.Client)
  - 기타 서비스들

**실행 내용**:
1. **Knowledge Base 조회**: `s.kbService.GetKnowledgeBaseByID(ctx, kbID)`
2. **파일 타입 검증**: `isValidFileType(fileName)`
3. **파일 해시 계산**: `calculateFileHash(file)` (중복 검사용)
4. **중복 파일 확인**: `s.repo.CheckKnowledgeExists(...)`
5. **저장 공간 할당량 확인**: tenant storage quota 검증
6. **Knowledge 레코드 생성**: `s.repo.CreateKnowledge(ctx, knowledge)`
7. **파일 저장**: `s.fileSvc.SaveFile(ctx, file, knowledge.TenantID, knowledge.ID)`
8. **Knowledge 레코드 업데이트**: `s.repo.UpdateKnowledge(ctx, knowledge)` (파일 경로 포함)
9. **비동기 작업 큐에 추가**: `s.task.Enqueue(task)` - 문서 처리 작업을 Asynq 큐에 추가
   - 작업 타입: `types.TypeDocumentProcess`
   - 큐 이름: "default"
10. **CSV/Excel 파일인 경우**: `NewDataTableSummaryTask()` 추가 작업 생성

---

## 주요 클래스 및 메서드 요약

### Frontend
1. **컴포넌트**: `menu.vue`
   - `handleDocUploadClick()` - 라인 727
   - `handleDocFileChange()` - 라인 763
   - `ensureDocKnowledgeBaseReady()` - 라인 710

2. **API 함수**: `frontend/src/api/knowledge-base/index.ts`
   - `uploadKnowledgeFile()` - 라인 44

### Backend
1. **Handler**: `internal/handler/knowledge.go`
   - `KnowledgeHandler` (struct) - 라인 20
   - `CreateKnowledgeFromFile()` - 라인 103

2. **Service**: `internal/application/service/knowledge.go`
   - `knowledgeService` (struct) - 라인 57
   - `CreateKnowledgeFromFile()` - 라인 144

3. **Router**: `internal/router/router.go`
   - `RegisterKnowledgeRoutes()` - 라인 140
   - 라우트 등록: `kb.POST("/file", handler.CreateKnowledgeFromFile)` - 라인 146

---

## 데이터 흐름

```
사용자 클릭
  ↓
handleDocUploadClick (menu.vue:727)
  ↓
파일 선택 다이얼로그
  ↓
handleDocFileChange (menu.vue:763)
  ↓
uploadKnowledgeFile API (index.ts:44)
  ↓
HTTP POST /api/v1/knowledge-bases/{kbId}/knowledge/file
  ↓
KnowledgeHandler.CreateKnowledgeFromFile (handler/knowledge.go:103)
  ↓
knowledgeService.CreateKnowledgeFromFile (service/knowledge.go:144)
  ↓
[Repository 레이어]
  - CreateKnowledge
  - UpdateKnowledge
[File Service]
  - SaveFile
[Task Queue]
  - Enqueue DocumentProcess task
  ↓
JSON 응답 반환
```

---

## 비동기 처리

파일 업로드 후, 문서 처리는 비동기 작업 큐(Asynq)를 통해 처리됩니다:
- **작업 타입**: `types.TypeDocumentProcess`
- **페이로드**: `DocumentProcessPayload` (파일 경로, 타입, 멀티모달 설정 등)
- **처리 내용**: 문서 파싱, 청킹, 임베딩 생성 등
