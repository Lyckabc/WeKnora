#!/usr/bin/env python3
"""
Neo4j와 Qdrant 연동 확인 스크립트

이 스크립트는 docker-compose.yml과 docs/neo4j_qdrant_setup.md를 참고하여
Neo4j와 Qdrant가 올바르게 설정되고 연동되어 있는지 확인합니다.
"""

import sys
import os
import argparse
from typing import Tuple, Optional
from urllib.parse import urlparse

try:
    from neo4j import GraphDatabase
except ImportError:
    print("ERROR: neo4j 패키지가 설치되지 않았습니다.")
    print("설치 방법: pip install neo4j")
    sys.exit(1)

try:
    import requests
except ImportError:
    print("ERROR: requests 패키지가 설치되지 않았습니다.")
    print("설치 방법: pip install requests")
    sys.exit(1)


class Colors:
    """터미널 색상 코드"""
    GREEN = '\033[92m'
    RED = '\033[91m'
    YELLOW = '\033[93m'
    BLUE = '\033[94m'
    RESET = '\033[0m'
    BOLD = '\033[1m'


def print_success(message: str):
    """성공 메시지 출력"""
    print(f"{Colors.GREEN}✓{Colors.RESET} {message}")


def print_error(message: str):
    """에러 메시지 출력"""
    print(f"{Colors.RED}✗{Colors.RESET} {message}")


def print_warning(message: str):
    """경고 메시지 출력"""
    print(f"{Colors.YELLOW}⚠{Colors.RESET} {message}")


def print_info(message: str):
    """정보 메시지 출력"""
    print(f"{Colors.BLUE}ℹ{Colors.RESET} {message}")


def print_header(message: str):
    """헤더 출력"""
    print(f"\n{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.RESET}")
    print(f"{Colors.BOLD}{Colors.BLUE}{message}{Colors.RESET}")
    print(f"{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.RESET}\n")


def check_neo4j_connection(uri: str, username: str, password: str) -> Tuple[bool, Optional[str]]:
    """
    Neo4j 연결 확인
    
    Args:
        uri: Neo4j URI (예: bolt://192.168.0.107:7687)
        username: Neo4j 사용자명
        password: Neo4j 비밀번호
    
    Returns:
        (성공 여부, 에러 메시지)
    """
    try:
        driver = GraphDatabase.driver(uri, auth=(username, password))
        
        # 연결 테스트
        with driver.session() as session:
            result = session.run("RETURN 1 as test")
            record = result.single()
            if record and record["test"] == 1:
                driver.close()
                return True, None
            else:
                driver.close()
                return False, "연결 테스트 쿼리 실패"
                
    except Exception as e:
        return False, str(e)


def check_neo4j_data(uri: str, username: str, password: str) -> Tuple[bool, dict]:
    """
    Neo4j 데이터 확인
    
    Returns:
        (성공 여부, 데이터 통계)
    """
    try:
        driver = GraphDatabase.driver(uri, auth=(username, password))
        stats = {}
        
        with driver.session() as session:
            # 노드 수 확인
            result = session.run("MATCH (n) RETURN count(n) as node_count")
            record = result.single()
            stats["node_count"] = record["node_count"] if record else 0
            
            # 관계 수 확인
            result = session.run("MATCH ()-[r]->() RETURN count(r) as rel_count")
            record = result.single()
            stats["rel_count"] = record["rel_count"] if record else 0
            
            # 엔티티 노드 확인 (WeKnora 형식)
            result = session.run(
                "MATCH (n) WHERE n.name IS NOT NULL RETURN count(n) as entity_count"
            )
            record = result.single()
            stats["entity_count"] = record["entity_count"] if record else 0
            
            # 레이블 목록 확인
            result = session.run("CALL db.labels() YIELD label RETURN collect(label) as labels")
            record = result.single()
            stats["labels"] = record["labels"] if record else []
            
        driver.close()
        return True, stats
        
    except Exception as e:
        return False, {"error": str(e)}


def check_neo4j_apoc(uri: str, username: str, password: str) -> bool:
    """
    Neo4j APOC 플러그인 확인
    
    Returns:
        APOC 설치 여부
    """
    try:
        driver = GraphDatabase.driver(uri, auth=(username, password))
        
        with driver.session() as session:
            # APOC 프로시저 확인
            result = session.run(
                "CALL dbms.procedures() YIELD name WHERE name STARTS WITH 'apoc' RETURN count(name) as apoc_count"
            )
            record = result.single()
            apoc_count = record["apoc_count"] if record else 0
            
        driver.close()
        return apoc_count > 0
        
    except Exception:
        return False


def check_qdrant_connection(host: str, port: int, api_key: Optional[str] = None, use_tls: bool = False) -> Tuple[bool, Optional[str]]:
    """
    Qdrant 연결 확인
    
    Args:
        host: Qdrant 호스트
        port: Qdrant REST API 포트 (기본값: 6333)
        api_key: Qdrant API 키 (선택사항)
        use_tls: TLS 사용 여부
    
    Returns:
        (성공 여부, 에러 메시지)
    """
    try:
        protocol = "https" if use_tls else "http"
        url = f"{protocol}://{host}:{port}/collections"
        
        headers = {}
        if api_key:
            headers["api-key"] = api_key
        
        response = requests.get(url, headers=headers, timeout=5)
        
        if response.status_code == 200:
            return True, None
        else:
            return False, f"HTTP {response.status_code}: {response.text}"
            
    except requests.exceptions.ConnectionError:
        return False, "연결할 수 없습니다. Qdrant 서비스가 실행 중인지 확인하세요."
    except requests.exceptions.Timeout:
        return False, "연결 시간 초과"
    except Exception as e:
        return False, str(e)


def check_qdrant_collections(host: str, port: int, api_key: Optional[str] = None, use_tls: bool = False) -> Tuple[bool, list]:
    """
    Qdrant 컬렉션 목록 확인
    
    Returns:
        (성공 여부, 컬렉션 목록)
    """
    try:
        protocol = "https" if use_tls else "http"
        url = f"{protocol}://{host}:{port}/collections"
        
        headers = {}
        if api_key:
            headers["api-key"] = api_key
        
        response = requests.get(url, headers=headers, timeout=5)
        
        if response.status_code == 200:
            data = response.json()
            collections = data.get("result", {}).get("collections", [])
            collection_names = [col.get("name", "") for col in collections]
            return True, collection_names
        else:
            return False, []
            
    except Exception as e:
        return False, []


def check_qdrant_collection_info(host: str, port: int, collection_name: str, api_key: Optional[str] = None, use_tls: bool = False) -> Tuple[bool, dict]:
    """
    Qdrant 컬렉션 상세 정보 확인
    
    Returns:
        (성공 여부, 컬렉션 정보)
    """
    try:
        protocol = "https" if use_tls else "http"
        url = f"{protocol}://{host}:{port}/collections/{collection_name}"
        
        headers = {}
        if api_key:
            headers["api-key"] = api_key
        
        response = requests.get(url, headers=headers, timeout=5)
        
        if response.status_code == 200:
            data = response.json()
            return True, data.get("result", {})
        else:
            return False, {}
            
    except Exception:
        return False, {}


def check_docker_containers() -> Tuple[bool, bool]:
    """
    Docker 컨테이너 실행 상태 확인
    
    Returns:
        (Neo4j 실행 여부, Qdrant 실행 여부)
    """
    try:
        import subprocess
        
        # Neo4j 컨테이너 확인
        result = subprocess.run(
            ["docker", "ps", "--filter", "name=WeKnora-neo4j", "--format", "{{.Names}}"],
            capture_output=True,
            text=True,
            timeout=5
        )
        neo4j_running = "WeKnora-neo4j" in result.stdout
        
        # Qdrant 컨테이너 확인
        result = subprocess.run(
            ["docker", "ps", "--filter", "name=WeKnora-qdrant", "--format", "{{.Names}}"],
            capture_output=True,
            text=True,
            timeout=5
        )
        qdrant_running = "WeKnora-qdrant" in result.stdout
        
        return neo4j_running, qdrant_running
        
    except Exception:
        # docker 명령어를 사용할 수 없는 경우 None 반환
        return None, None


def main():
    parser = argparse.ArgumentParser(
        description="Neo4j와 Qdrant 연동 확인 스크립트",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
예시:
  # 기본 설정 (localhost 사용)
  python check_neo4j_qdrant.py
  
  # Docker 네트워크 내부에서 실행하는 경우
  python check_neo4j_qdrant.py --neo4j-uri bolt://192.168.0.107:7687 --qdrant-host 192.168.0.108
  
  # 비밀번호 변경
  python check_neo4j_qdrant.py --neo4j-password mypassword
  
  # API 키가 있는 경우
  python check_neo4j_qdrant.py --qdrant-api-key your-api-key
        """
    )
    
    # Neo4j 설정
    parser.add_argument("--neo4j-uri", default="bolt://localhost:7687",
                       help="Neo4j URI (기본값: bolt://localhost:7687, Docker 네트워크 내부: bolt://192.168.0.107:7687)")
    parser.add_argument("--neo4j-username", default="neo4j",
                       help="Neo4j 사용자명 (기본값: neo4j)")
    parser.add_argument("--neo4j-password", default="password",
                       help="Neo4j 비밀번호 (기본값: password)")
    
    # Qdrant 설정
    parser.add_argument("--qdrant-host", default="localhost",
                       help="Qdrant 호스트 (기본값: localhost, Docker 네트워크 내부: 192.168.0.108)")
    parser.add_argument("--qdrant-port", type=int, default=6333,
                       help="Qdrant REST API 포트 (기본값: 6333)")
    parser.add_argument("--qdrant-api-key", default=None,
                       help="Qdrant API 키 (선택사항)")
    parser.add_argument("--qdrant-use-tls", action="store_true",
                       help="Qdrant TLS 사용")
    
    args = parser.parse_args()
    
    print_header("Neo4j & Qdrant 연동 확인")
    
    # Docker 컨테이너 상태 확인
    print_info("Docker 컨테이너 상태 확인 중...")
    neo4j_container, qdrant_container = check_docker_containers()
    
    if neo4j_container is not None:
        if neo4j_container:
            print_success("Neo4j 컨테이너 (WeKnora-neo4j) 실행 중")
        else:
            print_warning("Neo4j 컨테이너 (WeKnora-neo4j)가 실행되지 않았습니다")
    
    if qdrant_container is not None:
        if qdrant_container:
            print_success("Qdrant 컨테이너 (WeKnora-qdrant) 실행 중")
        else:
            print_warning("Qdrant 컨테이너 (WeKnora-qdrant)가 실행되지 않았습니다")
    
    # Neo4j 확인
    print_header("Neo4j 연결 확인")
    print_info(f"URI: {args.neo4j_uri}")
    print_info(f"Username: {args.neo4j_username}")
    
    success, error = check_neo4j_connection(args.neo4j_uri, args.neo4j_username, args.neo4j_password)
    if success:
        print_success("Neo4j 연결 성공")
        
        # Neo4j 데이터 확인
        print_info("Neo4j 데이터 확인 중...")
        data_success, stats = check_neo4j_data(args.neo4j_uri, args.neo4j_username, args.neo4j_password)
        
        if data_success:
            print_success(f"노드 수: {stats.get('node_count', 0)}")
            print_success(f"관계 수: {stats.get('rel_count', 0)}")
            print_success(f"엔티티 노드 수: {stats.get('entity_count', 0)}")
            
            labels = stats.get('labels', [])
            if labels:
                print_success(f"레이블: {', '.join(labels[:10])}" + (f" (총 {len(labels)}개)" if len(labels) > 10 else ""))
            else:
                print_warning("레이블이 없습니다 (데이터가 아직 저장되지 않았을 수 있습니다)")
        else:
            print_error(f"데이터 확인 실패: {stats.get('error', 'Unknown error')}")
        
        # APOC 플러그인 확인
        print_info("APOC 플러그인 확인 중...")
        if check_neo4j_apoc(args.neo4j_uri, args.neo4j_username, args.neo4j_password):
            print_success("APOC 플러그인 설치됨")
        else:
            print_warning("APOC 플러그인이 설치되지 않았거나 확인할 수 없습니다")
    else:
        print_error(f"Neo4j 연결 실패: {error}")
    
    # Qdrant 확인
    print_header("Qdrant 연결 확인")
    print_info(f"Host: {args.qdrant_host}")
    print_info(f"Port: {args.qdrant_port}")
    if args.qdrant_api_key:
        print_info("API Key: 설정됨")
    if args.qdrant_use_tls:
        print_info("TLS: 사용")
    
    success, error = check_qdrant_connection(
        args.qdrant_host, args.qdrant_port, args.qdrant_api_key, args.qdrant_use_tls
    )
    
    if success:
        print_success("Qdrant 연결 성공")
        
        # 컬렉션 목록 확인
        print_info("Qdrant 컬렉션 확인 중...")
        coll_success, collections = check_qdrant_collections(
            args.qdrant_host, args.qdrant_port, args.qdrant_api_key, args.qdrant_use_tls
        )
        
        if coll_success:
            if collections:
                print_success(f"컬렉션 수: {len(collections)}")
                for collection in collections:
                    print_info(f"  - {collection}")
                    
                    # 컬렉션 상세 정보
                    info_success, info = check_qdrant_collection_info(
                        args.qdrant_host, args.qdrant_port, collection,
                        args.qdrant_api_key, args.qdrant_use_tls
                    )
                    if info_success:
                        points_count = info.get("points_count", 0)
                        vectors_count = info.get("vectors_count", 0)
                        if points_count > 0:
                            print_success(f"    포인트 수: {points_count}")
                        else:
                            print_warning(f"    포인트 수: 0 (데이터가 아직 저장되지 않았을 수 있습니다)")
            else:
                print_warning("컬렉션이 없습니다 (데이터가 아직 저장되지 않았을 수 있습니다)")
        else:
            print_error("컬렉션 목록을 가져올 수 없습니다")
    else:
        print_error(f"Qdrant 연결 실패: {error}")
    
    # 종합 결과
    print_header("종합 결과")
    
    # Neo4j 최종 확인
    neo4j_ok, _ = check_neo4j_connection(args.neo4j_uri, args.neo4j_username, args.neo4j_password)
    if neo4j_ok:
        print_success("Neo4j: 정상 작동")
    else:
        print_error("Neo4j: 연결 실패")
    
    # Qdrant 최종 확인
    qdrant_ok, _ = check_qdrant_connection(
        args.qdrant_host, args.qdrant_port, args.qdrant_api_key, args.qdrant_use_tls
    )
    if qdrant_ok:
        print_success("Qdrant: 정상 작동")
    else:
        print_error("Qdrant: 연결 실패")
    
    # 연동 상태
    if neo4j_ok and qdrant_ok:
        print_success("Neo4j와 Qdrant 모두 정상 작동 중입니다!")
        print_info("두 서비스가 올바르게 연동되어 있습니다.")
        return 0
    else:
        print_error("일부 서비스에 문제가 있습니다. 위의 에러 메시지를 확인하세요.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
