#!/usr/bin/env python3
"""
WeKnora-app 컨테이너 내부에서 Neo4j와 Qdrant 연동 확인 스크립트

이 스크립트는 docker-compose.yml의 환경변수를 참고하여
WeKnora-app 컨테이너 내부에서 Neo4j와 Qdrant에 접근할 수 있는지 확인합니다.

사용 방법:
    docker exec -it WeKnora-app python3 /path/to/check_neo4j_qdrant_internal.py
또는
    docker exec -it WeKnora-app bash
    python3 check_neo4j_qdrant_internal.py
"""

import sys
import os
from typing import Tuple, Optional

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


def get_env_var(name: str, default: str = "") -> str:
    """환경변수 읽기"""
    return os.getenv(name, default)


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


def check_network_connectivity(host: str, port: int) -> Tuple[bool, str]:
    """
    네트워크 연결성 확인 (간단한 TCP 연결 테스트)
    
    Returns:
        (성공 여부, 메시지)
    """
    try:
        import socket
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(3)
        result = sock.connect_ex((host, port))
        sock.close()
        if result == 0:
            return True, "포트 접근 가능"
        else:
            return False, f"포트 {port}에 접근할 수 없습니다"
    except Exception as e:
        return False, f"연결 테스트 실패: {str(e)}"


def main():
    print_header("WeKnora-app 컨테이너 내부에서 Neo4j & Qdrant 연동 확인")
    
    # 환경변수에서 설정 읽기
    print_info("환경변수에서 설정 읽는 중...")
    
    # Neo4j 설정
    neo4j_enable = get_env_var("NEO4J_ENABLE", "").lower() == "true"
    neo4j_uri = get_env_var("NEO4J_URI", "bolt://192.168.0.107:7687")
    neo4j_username = get_env_var("NEO4J_USERNAME", "neo4j")
    neo4j_password = get_env_var("NEO4J_PASSWORD", "password")
    
    # Qdrant 설정
    qdrant_host = get_env_var("QDRANT_HOST", "192.168.0.108")
    qdrant_port = int(get_env_var("QDRANT_PORT", "6334"))
    qdrant_rest_port = 6333  # REST API는 일반적으로 6333 포트
    qdrant_api_key = get_env_var("QDRANT_API_KEY", "")
    qdrant_use_tls = get_env_var("QDRANT_USE_TLS", "false").lower() in ("true", "1", "yes")
    qdrant_collection = get_env_var("QDRANT_COLLECTION", "weknora_embeddings")
    
    # Qdrant 호스트가 localhost인 경우 경고
    if qdrant_host in ("localhost", "127.0.0.1"):
        print_warning(f"QDRANT_HOST가 '{qdrant_host}'로 설정되어 있습니다.")
        print_warning("Docker 네트워크 내부에서는 컨테이너 IP 주소(192.168.0.108) 또는 서비스 이름(qdrant)을 사용해야 합니다.")
        print_info("docker-compose.yml의 기본값: 192.168.0.108")
        print_info("서비스 이름으로 접근하려면: qdrant")
    
    # RETRIEVE_DRIVER 확인
    retrieve_driver = get_env_var("RETRIEVE_DRIVER", "")
    enable_graph_rag = get_env_var("ENABLE_GRAPH_RAG", "").lower() == "true"
    
    # 설정 정보 출력
    print_header("현재 설정")
    print_info(f"NEO4J_ENABLE: {neo4j_enable}")
    print_info(f"NEO4J_URI: {neo4j_uri}")
    print_info(f"NEO4J_USERNAME: {neo4j_username}")
    print_info(f"NEO4J_PASSWORD: {'*' * len(neo4j_password) if neo4j_password else '(설정되지 않음)'}")
    print_info(f"QDRANT_HOST: {qdrant_host}")
    print_info(f"QDRANT_PORT: {qdrant_port} (gRPC)")
    print_info(f"QDRANT_REST_PORT: {qdrant_rest_port} (REST API)")
    print_info(f"QDRANT_COLLECTION: {qdrant_collection}")
    print_info(f"QDRANT_API_KEY: {'설정됨' if qdrant_api_key else '설정되지 않음'}")
    print_info(f"QDRANT_USE_TLS: {qdrant_use_tls}")
    print_info(f"RETRIEVE_DRIVER: {retrieve_driver if retrieve_driver else '(설정되지 않음)'}")
    print_info(f"ENABLE_GRAPH_RAG: {enable_graph_rag}")
    
    # Neo4j 확인
    print_header("Neo4j 연결 확인")
    
    if not neo4j_enable:
        print_warning("NEO4J_ENABLE가 false로 설정되어 있습니다. Neo4j는 비활성화되어 있습니다.")
    else:
        # URI에서 호스트와 포트 추출
        try:
            from urllib.parse import urlparse
            parsed = urlparse(neo4j_uri)
            neo4j_host = parsed.hostname or "192.168.0.107"
            neo4j_port = parsed.port or 7687
        except:
            neo4j_host = "192.168.0.107"
            neo4j_port = 7687
        
        # 네트워크 연결성 확인
        print_info(f"네트워크 연결성 확인: {neo4j_host}:{neo4j_port}")
        net_ok, net_msg = check_network_connectivity(neo4j_host, neo4j_port)
        if net_ok:
            print_success(net_msg)
        else:
            print_error(net_msg)
        
        # Neo4j 연결 확인
        print_info(f"Neo4j 연결 시도: {neo4j_uri}")
        success, error = check_neo4j_connection(neo4j_uri, neo4j_username, neo4j_password)
        
        if success:
            print_success("Neo4j 연결 성공")
            
            # Neo4j 데이터 확인
            print_info("Neo4j 데이터 확인 중...")
            data_success, stats = check_neo4j_data(neo4j_uri, neo4j_username, neo4j_password)
            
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
            if check_neo4j_apoc(neo4j_uri, neo4j_username, neo4j_password):
                print_success("APOC 플러그인 설치됨")
            else:
                print_warning("APOC 플러그인이 설치되지 않았거나 확인할 수 없습니다")
        else:
            print_error(f"Neo4j 연결 실패: {error}")
    
    # Qdrant 확인
    print_header("Qdrant 연결 확인")
    
    # RETRIEVE_DRIVER 확인
    if retrieve_driver and "qdrant" not in retrieve_driver.lower():
        print_warning(f"RETRIEVE_DRIVER에 'qdrant'가 포함되어 있지 않습니다: {retrieve_driver}")
        print_warning("Qdrant를 사용하려면 RETRIEVE_DRIVER에 'qdrant'를 포함해야 합니다.")
    
    # 네트워크 연결성 확인 (gRPC 포트)
    print_info(f"네트워크 연결성 확인 (gRPC): {qdrant_host}:{qdrant_port}")
    net_ok, net_msg = check_network_connectivity(qdrant_host, qdrant_port)
    if net_ok:
        print_success(net_msg)
    else:
        print_error(net_msg)
        # localhost로 실패한 경우 다른 호스트명 시도
        if qdrant_host in ("localhost", "127.0.0.1"):
            print_info("localhost로 접근 실패. 다른 호스트명으로 시도 중...")
            for alt_host in ["qdrant", "192.168.0.108"]:
                print_info(f"  - {alt_host}:{qdrant_port} 시도 중...")
                alt_ok, alt_msg = check_network_connectivity(alt_host, qdrant_port)
                if alt_ok:
                    print_success(f"  {alt_host}:{qdrant_port} 접근 가능!")
                    qdrant_host = alt_host
                    break
    
    # REST API 포트 확인
    print_info(f"네트워크 연결성 확인 (REST): {qdrant_host}:{qdrant_rest_port}")
    rest_ok, rest_msg = check_network_connectivity(qdrant_host, qdrant_rest_port)
    if rest_ok:
        print_success(rest_msg)
    else:
        print_error(rest_msg)
        # localhost로 실패한 경우 다른 호스트명 시도
        if qdrant_host in ("localhost", "127.0.0.1"):
            print_info("localhost로 접근 실패. 다른 호스트명으로 시도 중...")
            for alt_host in ["qdrant", "192.168.0.108"]:
                print_info(f"  - {alt_host}:{qdrant_rest_port} 시도 중...")
                alt_ok, alt_msg = check_network_connectivity(alt_host, qdrant_rest_port)
                if alt_ok:
                    print_success(f"  {alt_host}:{qdrant_rest_port} 접근 가능!")
                    qdrant_host = alt_host
                    break
    
    # Qdrant REST API 연결 확인
    print_info(f"Qdrant REST API 연결 시도: {qdrant_host}:{qdrant_rest_port}")
    success, error = check_qdrant_connection(
        qdrant_host, qdrant_rest_port, qdrant_api_key, qdrant_use_tls
    )
    
    if success:
        print_success("Qdrant 연결 성공")
        
        # 컬렉션 목록 확인
        print_info("Qdrant 컬렉션 확인 중...")
        coll_success, collections = check_qdrant_collections(
            qdrant_host, qdrant_rest_port, qdrant_api_key, qdrant_use_tls
        )
        
        if coll_success:
            if collections:
                print_success(f"컬렉션 수: {len(collections)}")
                for collection in collections:
                    print_info(f"  - {collection}")
                    
                    # 컬렉션 상세 정보
                    info_success, info = check_qdrant_collection_info(
                        qdrant_host, qdrant_rest_port, collection,
                        qdrant_api_key, qdrant_use_tls
                    )
                    if info_success:
                        points_count = info.get("points_count", 0)
                        vectors_count = info.get("vectors_count", 0)
                        if points_count > 0:
                            print_success(f"    포인트 수: {points_count}")
                        else:
                            print_warning(f"    포인트 수: 0 (데이터가 아직 저장되지 않았을 수 있습니다)")
                
                # 기본 컬렉션 확인
                if qdrant_collection:
                    matching_collections = [c for c in collections if qdrant_collection in c]
                    if matching_collections:
                        print_success(f"기본 컬렉션 '{qdrant_collection}' 관련 컬렉션 발견: {', '.join(matching_collections)}")
                    else:
                        print_warning(f"기본 컬렉션 '{qdrant_collection}' 관련 컬렉션이 없습니다 (데이터가 아직 저장되지 않았을 수 있습니다)")
            else:
                print_warning("컬렉션이 없습니다 (데이터가 아직 저장되지 않았을 수 있습니다)")
        else:
            print_error("컬렉션 목록을 가져올 수 없습니다")
    else:
        print_error(f"Qdrant 연결 실패: {error}")
    
    # 종합 결과
    print_header("종합 결과")
    
    # Neo4j 최종 확인
    if neo4j_enable:
        neo4j_ok, _ = check_neo4j_connection(neo4j_uri, neo4j_username, neo4j_password)
        if neo4j_ok:
            print_success("Neo4j: 정상 작동")
        else:
            print_error("Neo4j: 연결 실패")
    else:
        print_warning("Neo4j: 비활성화됨 (NEO4J_ENABLE=false)")
    
    # Qdrant 최종 확인
    qdrant_ok, _ = check_qdrant_connection(
        qdrant_host, qdrant_rest_port, qdrant_api_key, qdrant_use_tls
    )
    if qdrant_ok:
        print_success("Qdrant: 정상 작동")
    else:
        print_error("Qdrant: 연결 실패")
    
    # 설정 권장사항
    print_header("설정 권장사항")
    
    recommendations = []
    
    if not neo4j_enable and enable_graph_rag:
        recommendations.append("ENABLE_GRAPH_RAG=true인데 NEO4J_ENABLE가 false입니다. GraphRAG를 사용하려면 NEO4J_ENABLE=true로 설정하세요.")
    
    if retrieve_driver and "qdrant" not in retrieve_driver.lower():
        recommendations.append("Qdrant를 사용하려면 RETRIEVE_DRIVER에 'qdrant'를 포함하세요. 예: RETRIEVE_DRIVER=qdrant")
    elif not retrieve_driver:
        recommendations.append("RETRIEVE_DRIVER가 설정되지 않았습니다. Qdrant를 사용하려면 RETRIEVE_DRIVER=qdrant로 설정하세요.")
    
    if recommendations:
        for rec in recommendations:
            print_warning(rec)
    else:
        print_success("설정이 올바르게 구성되어 있습니다.")
    
    # 연동 상태
    neo4j_final_ok = neo4j_enable and check_neo4j_connection(neo4j_uri, neo4j_username, neo4j_password)[0]
    
    if neo4j_final_ok and qdrant_ok:
        print_success("\nNeo4j와 Qdrant 모두 정상 작동 중입니다!")
        print_info("두 서비스가 올바르게 연동되어 있습니다.")
        return 0
    else:
        print_error("\n일부 서비스에 문제가 있습니다. 위의 에러 메시지를 확인하세요.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
