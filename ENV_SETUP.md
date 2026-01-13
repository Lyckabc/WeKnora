# .env 파일 설정 가이드

## .env 파일 생성 방법

`.env` 파일은 gitignore에 포함되어 있어 직접 생성해야 합니다.

### 방법 1: .env.jenkins 파일 복사 (권장)

```bash
cp .env.jenkins .env
```

### 방법 2: env.example 파일 복사

```bash
cp env.example .env
```

## ⚠️ 중요: 프로덕션 환경 설정 변경 사항

다음 값들은 **반드시 프로덕션 환경에 맞게 변경**해야 합니다:

1. **DB_PASSWORD** - 데이터베이스 비밀번호
2. **REDIS_PASSWORD** - Redis 비밀번호  
3. **JWT_SECRET** - JWT 토큰 시크릿 키 (강력한 랜덤 문자열 권장)
4. **TENANT_AES_KEY** - 테넌트 암호화 키 (32자 이상 권장)
5. **NEO4J_PASSWORD** - Neo4j 비밀번호 (Neo4j 사용 시)
6. **MINIO_ACCESS_KEY_ID**, **MINIO_SECRET_ACCESS_KEY** - MinIO 인증 정보 (MinIO 사용 시)

## Jenkins에서 .env 파일 관리

Jenkinsfile은 다음 순서로 .env 파일을 찾습니다:

1. 기존 `.env` 파일이 있으면 사용
2. 없으면 `env.example`을 복사하여 생성
3. 생성 후 **반드시 민감한 정보를 실제 값으로 변경**해야 합니다

## 보안 권장 사항

1. **Jenkins Credentials 사용**: 민감한 정보는 Jenkins Credentials로 관리하고 Jenkinsfile에서 주입
2. **환경 변수 분리**: 개발/스테이징/프로덕션 환경별로 다른 .env 파일 사용
3. **.env 파일 보호**: .env 파일이 Git에 커밋되지 않도록 .gitignore 확인

## .env 파일 위치

`.env` 파일은 프로젝트 루트 디렉토리(`docker-compose.yml`과 같은 위치)에 있어야 합니다.
