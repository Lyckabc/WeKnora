# CI/CD 구축 전 확인 사항

## 1. Jenkins 환경 설정

### 1.1 필수 도구 설치 확인
- [ ] **Docker 설치 확인**
  - Jenkins agent 노드에 Docker가 설치되어 있어야 함
  - `docker --version` 명령어로 확인
  - Jenkins 사용자가 docker 그룹에 속해 있어야 함

- [ ] **Docker Compose 설치 확인**
  - `docker compose version` 또는 `docker-compose --version` 명령어로 확인
  - 최신 버전 권장 (v2.0 이상)

- [ ] **필수 명령어 확인**
  - `curl`, `hostname`, `grep` 등 기본 명령어 사용 가능 여부

### 1.2 Jenkins Agent 권한 설정
- [ ] Jenkins agent 노드에서 Docker 명령어 실행 권한 확인
- [ ] Jenkins 사용자가 Docker 소켓에 접근 가능한지 확인 (`/var/run/docker.sock`)
- [ ] 포트 바인딩 권한 확인 (80, 8080, 50051 등)

### 1.3 네트워크 설정
- [ ] Jenkins agent의 IP 주소 확인 (현재: 192.168.0.22)
- [ ] 방화벽 규칙 확인 (필요한 포트가 열려있는지)
- [ ] Docker 네트워크 격리 설정 확인

## 2. 환경 변수 및 보안 설정

### 2.1 .env 파일 관리
- [ ] `.env` 파일이 `.gitignore`에 포함되어 있는지 확인
- [x] Jenkins에서 `.env` 파일을 안전하게 관리할 방법 결정
  - 옵션 3: Jenkinsfile에서 환경 변수로 주입

### 2.2 민감한 정보 관리
다음 값들은 실제 환경에 맞게 변경 필요:
- [ ] `DB_PASSWORD` - 데이터베이스 비밀번호
- [ ] `REDIS_PASSWORD` - Redis 비밀번호
- [ ] `JWT_SECRET` - JWT 토큰 시크릿 키
- [ ] `TENANT_AES_KEY` - 테넌트 암호화 키
- [ ] `NEO4J_PASSWORD` - Neo4j 비밀번호
- [ ] `MINIO_ACCESS_KEY_ID`, `MINIO_SECRET_ACCESS_KEY` - MinIO 인증 정보
- [ ] `QDRANT_API_KEY` - Qdrant API 키 (사용 시)
- [ ] LLM/Embedding 모델 API 키들

### 2.3 환경별 설정 분리
- 한개의 환경만 사용

## 3. Docker Compose 실행 전/후 작업

### 3.1 기존 서비스 정리
- [ ] 기존 컨테이너 중지 및 제거 전략
  - `docker compose down`
  - 데이터 보존.

### 3.2 이미지 관리
- [ ] 이미지 빌드 전략 결정
  - 로컬 빌드 vs Docker Hub에서 pull
  - `WEKNORA_VERSION` 환경 변수로 버전 관리

### 3.3 헬스체크 및 검증
- [ ] 서비스 시작 후 헬스체크 대기 시간 설정
- [ ] 각 서비스의 헬스체크 엔드포인트 확인
  - app: `http://localhost:8080/health`
  - docreader: gRPC health check
  - postgres: `pg_isready`
- [ ] 서비스 정상 동작 확인 스크립트 작성

## 4. 배포 전략

### 4.1 배포 방식 결정
- [ ] **무중단 배포**.
- [ ] 롤링 업데이트 전략
- [ ] 롤백 계획

### 4.2 데이터 백업
- [ ] 배포 전 데이터베이스 백업 여부
- [ ] 볼륨 데이터 백업 전략
- [ ] 백업 복원 절차 문서화

### 4.3 로그 관리
- [ ] Docker Compose 로그 수집 방법
- [ ] 로그 보관 기간 및 위치
- [ ] 에러 로그 모니터링 방법

## 5. 리소스 및 성능

### 5.1 시스템 리소스
- [ ] Jenkins agent 노드의 메모리/CPU 확인
- [ ] Docker 데몬 리소스 제한 설정
- [ ] 디스크 공간 확인 (이미지, 볼륨 등)

### 5.2 포트 충돌 확인
- [ ] 다음 포트들이 사용 가능한지 확인:
  - 80 (frontend)
  - 8080 (app)
  - 50051 (docreader)
  - 5432 (postgres)
  - 6379 (redis)
  - 9000, 9001 (minio)
  - 6333, 6334 (qdrant)
  - 7474, 7687 (neo4j)
  - 16686 (jaeger)

## 6. 모니터링 및 알림

### 6.1 배포 상태 알림
- [ ] 배포 성공/실패 시 알림 설정 (이메일, 슬랙 등)
- [ ] 배포 로그 저장 위치

### 6.2 서비스 모니터링
- [ ] 서비스 가용성 모니터링 도구 연동
- [ ] 에러 알림 설정

## 7. 테스트 및 검증

### 7.1 배포 후 검증
- [ ] API 엔드포인트 테스트
- [ ] 프론트엔드 접근 테스트
- [ ] 데이터베이스 연결 테스트
- [ ] 벡터 검색 기능 테스트 (사용 시)

### 7.2 스모크 테스트
- [ ] 기본 기능 동작 확인 스크립트
- [ ] 자동화된 테스트 실행 여부

## 8. 기타 고려사항

### 8.1 버전 관리
- [ ] `WEKNORA_VERSION` 환경 변수로 버전 관리
- [ ] Git 태그와 Docker 이미지 태그 매핑

### 8.2 환경별 설정
- [ ] 개발/스테이징/프로덕션 환경별 docker-compose 파일 분리 여부
- [ ] 프로파일 사용 (`--profile` 옵션)

### 8.3 의존성 서비스
- [ ] 외부 서비스 의존성 확인 (Ollama, LLM API 등)
- [ ] 네트워크 연결 확인

---

## 다음 단계

위 항목들을 확인한 후:
1. `.env` 파일 생성 및 설정
2. `Jenkinsfile` 작성 및 테스트
3. 첫 배포 실행 및 검증
4. 모니터링 및 알림 설정
