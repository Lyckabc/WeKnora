pipeline {
    agent {
        label 'macvlan-node' // 3단계에서 설정한 Label
    }
    
    environment {
        // Docker Compose 파일 경로
        COMPOSE_FILE = 'docker-compose.yml'
        // 프로젝트 디렉토리
        PROJECT_DIR = "${WORKSPACE}"
    }
    
    stages {
        stage('Check IP') {
            steps {
                script {
                    // 실제로 192.168.0.22 인지 확인
                    def ip = sh(script: 'hostname -I | awk \'{print $1}\'', returnStdout: true).trim()
                    echo "현재 Jenkins Agent IP: ${ip}"
                }
            }
        }
        
        stage('Check Prerequisites') {
            steps {
                script {
                    // Docker 설치 확인
                    sh '''
                        echo "=== Docker Version ==="
                        docker --version || { echo "Docker is not installed!"; exit 1; }
                        
                        echo "=== Docker Compose Version ==="
                        docker compose version || docker-compose --version || { echo "Docker Compose is not installed!"; exit 1; }
                        
                        echo "=== Docker Daemon Status ==="
                        docker info > /dev/null 2>&1 || { echo "Docker daemon is not running!"; exit 1; }
                    '''
                }
            }
        }
        
        stage('Prepare Environment') {
            steps {
                script {
                    // .env 파일이 존재하는지 확인
                    sh '''
                        if [ ! -f .env ]; then
                            echo "Warning: .env file not found. Creating from env.example..."
                            if [ -f env.example ]; then
                                cp env.example .env
                                echo "Created .env from env.example. Please review and update sensitive values!"
                            else
                                echo "Error: env.example file not found!"
                                exit 1
                            fi
                        else
                            echo ".env file exists. Using existing configuration."
                        fi
                    '''
                    
                    // .env 파일 내용 확인 (민감한 정보는 마스킹)
                    sh '''
                        echo "=== Environment Variables Check ==="
                        if [ -f .env ]; then
                            echo "Required environment variables:"
                            grep -E "^(DB_USER|DB_PASSWORD|DB_NAME|REDIS_PASSWORD|JWT_SECRET|TENANT_AES_KEY)=" .env | sed 's/=.*/=***/' || true
                        fi
                    '''
                }
            }
        }
        
        stage('Stop Existing Services') {
            steps {
                script {
                    dir("${PROJECT_DIR}") {
                        sh '''
                            echo "=== Stopping existing services ==="
                            # 기존 컨테이너 중지 (볼륨은 유지)
                            docker compose -f ${COMPOSE_FILE} down --remove-orphans || true
                            
                            # 사용하지 않는 이미지 정리 (선택사항)
                            # docker image prune -f || true
                        '''
                    }
                }
            }
        }
        
        stage('Pull/Build Images') {
            steps {
                script {
                    dir("${PROJECT_DIR}") {
                        sh '''
                            echo "=== Pulling/Building Docker images ==="
                            # 이미지 pull (또는 빌드)
                            # WEKNORA_VERSION이 latest인 경우 이미지를 pull
                            # 로컬 빌드가 필요한 경우 아래 주석 해제
                            # docker compose -f ${COMPOSE_FILE} build --no-cache
            
                            # 또는 이미지만 pull
                            docker compose -f ${COMPOSE_FILE} pull || echo "Some images may need to be built locally"
                        '''
                    }
                }
            }
        }
        
        stage('Start Services') {
            steps {
                script {
                    dir("${PROJECT_DIR}") {
                        sh '''
                            echo "=== Starting services with Docker Compose ==="
                            # 서비스 시작 (백그라운드)
                            docker compose -f ${COMPOSE_FILE} up -d
                            
                            echo "=== Waiting for services to be healthy ==="
                            # 서비스가 시작될 때까지 대기
                            sleep 10
                        '''
                    }
                }
            }
        }
        
        stage('Health Check') {
            steps {
                script {
                    dir("${PROJECT_DIR}") {
                        sh '''
                            echo "=== Checking service health ==="
                            
                            # 컨테이너 상태 확인
                            echo "Container status:"
                            docker compose -f ${COMPOSE_FILE} ps
                            
                            # 헬스체크 대기 (최대 120초)
                            echo "Waiting for services to be healthy..."
                            timeout=120
                            elapsed=0
                            
                            while [ $elapsed -lt $timeout ]; do
                                # PostgreSQL 헬스체크
                                if docker exec WeKnora-postgres pg_isready -U postgres > /dev/null 2>&1; then
                                    echo "✓ PostgreSQL is ready"
                                else
                                    echo "✗ PostgreSQL is not ready yet"
                                fi
                                
                                # App 헬스체크
                                if curl -f http://localhost:8080/health > /dev/null 2>&1; then
                                    echo "✓ App service is healthy"
                                    break
                                else
                                    echo "✗ App service is not healthy yet (elapsed: ${elapsed}s)"
                                fi
                                
                                sleep 5
                                elapsed=$((elapsed + 5))
                            done
                            
                            if [ $elapsed -ge $timeout ]; then
                                echo "Warning: Some services may not be healthy after ${timeout} seconds"
                                docker compose -f ${COMPOSE_FILE} logs --tail=50
                            fi
                        '''
                    }
                }
            }
        }
        
        stage('Verify Services') {
            steps {
                script {
                    dir("${PROJECT_DIR}") {
                        sh '''
                            echo "=== Verifying services ==="
                            
                            # 모든 컨테이너가 실행 중인지 확인
                            containers=$(docker compose -f ${COMPOSE_FILE} ps -q)
                            running_containers=$(docker ps -q)
                            
                            for container in $containers; do
                                if echo "$running_containers" | grep -q "$container"; then
                                    container_name=$(docker inspect --format='{{.Name}}' $container | sed 's/\///')
                                    echo "✓ $container_name is running"
                                else
                                    container_name=$(docker inspect --format='{{.Name}}' $container 2>/dev/null | sed 's/\///' || echo "unknown")
                                    echo "✗ $container_name is not running"
                                fi
                            done
                            
                            # 서비스 로그 확인 (최근 20줄)
                            echo ""
                            echo "=== Recent service logs ==="
                            docker compose -f ${COMPOSE_FILE} logs --tail=20
                        '''
                    }
                }
            }
        }
    }
    
    post {
        success {
            script {
                echo "=== Deployment completed successfully ==="
                dir("${PROJECT_DIR}") {
                    sh '''
                        echo "Services are running:"
                        docker compose -f ${COMPOSE_FILE} ps
                        echo ""
                        echo "Access URLs:"
                        echo "  Frontend: http://localhost:${FRONTEND_PORT:-80}"
                        echo "  App API: http://localhost:${APP_PORT:-8080}"
                        echo "  DocReader: localhost:${DOCREADER_PORT:-50051}"
                    '''
                }
            }
        }
        failure {
            script {
                echo "=== Deployment failed ==="
                dir("${PROJECT_DIR}") {
                    sh '''
                        echo "Error logs:"
                        docker compose -f ${COMPOSE_FILE} logs --tail=100
                        echo ""
                        echo "Container status:"
                        docker compose -f ${COMPOSE_FILE} ps
                    '''
                }
            }
        }
        always {
            script {
                echo "=== Cleanup (if needed) ==="
                // 필요시 정리 작업 수행
                // 주의: 실제 데이터를 삭제하지 않도록 주의
            }
        }
    }
}