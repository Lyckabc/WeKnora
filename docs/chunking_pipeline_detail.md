# Chunking 파이프라인 상세 분석

## 개요

이 문서는 WeKnora 시스템에서 문서를 Chunk로 분할하는 전체 파이프라인을 단계별로 상세히 설명합니다.

---

## 1. 전체 파이프라인 개요

### 1.1 전체 흐름도

```
[사용자] 문서 업로드
    ↓
[Go Service] ProcessDocument() - 비동기 작업 큐에 등록
    ↓
[Go Service] DocReader gRPC 호출
    ↓
[Python DocReader Service] 문서 파싱 및 Chunking
    ├── BaseParser.parse()
    ├── TextSplitter.split_text()
    └── process_chunks_images() (다중 모달 처리)
    ↓
[Go Service] processChunks() - Chunk 저장 및 Embedding
    ├── Chunk 객체 생성
    ├── 데이터베이스 저장
    └── Embedding 생성 및 인덱싱
```

### 1.2 주요 컴포넌트

1. **Go 서비스**: `internal/application/service/knowledge.go`
   - `ProcessDocument()`: 문서 처리 작업 핸들러
   - `processChunks()`: Chunk 처리 및 Embedding 생성

2. **Python DocReader 서비스**: `docreader/`
   - `BaseParser`: 문서 파싱 기본 클래스
   - `TextSplitter`: 텍스트 분할 클래스
   - `DocReaderServicer`: gRPC 서비스 구현

---

## 2. 단계 1: 문서 업로드 및 작업 등록

### 2.1 ProcessDocument 진입점

**위치**: `internal/application/service/knowledge.go` (라인 6163)

```go
func (s *knowledgeService) ProcessDocument(ctx context.Context, t *asynq.Task) error
```

### 2.2 주요 처리 단계

#### 2.2.1 페이로드 파싱 및 초기화

```go
var payload types.DocumentProcessPayload
json.Unmarshal(t.Payload(), &payload)

ctx = logger.WithRequestID(ctx, payload.RequestId)
ctx = context.WithValue(ctx, types.TenantIDContextKey, payload.TenantID)
```

#### 2.2.2 상태 확인 및 업데이트

1. **Knowledge 레코드 조회**
   ```go
   knowledge, err := s.repo.GetKnowledgeByID(ctx, payload.TenantID, payload.KnowledgeID)
   ```

2. **상태 검증**
   - `ParseStatus == "completed"`: 이미 완료된 경우 스킵 (멱등성)
   - `ParseStatus == "deleting"`: 삭제 중인 경우 중단
   - `ParseStatus == "failed"`: 실패한 경우 재시도 가능 여부 확인

3. **상태 업데이트**
   ```go
   knowledge.ParseStatus = "processing"
   s.repo.UpdateKnowledge(ctx, knowledge)
   ```

#### 2.2.3 Knowledge Base 설정 조회

```go
kb, err := s.kbService.GetKnowledgeBaseByID(ctx, payload.KnowledgeBaseID)
```

**주요 설정**:
- `ChunkingConfig.ChunkSize`: 청크 크기 (기본값: 512)
- `ChunkingConfig.ChunkOverlap`: 청크 오버랩 (기본값: 50-100)
- `ChunkingConfig.Separators`: 텍스트 구분자
- `EmbeddingModelID`: 임베딩 모델 ID
- `StorageConfig`: 스토리지 설정 (이미지 저장용)

---

## 3. 단계 2: DocReader 서비스 호출

### 3.1 파일 업로드 처리

**위치**: `internal/application/service/knowledge.go` (라인 6364-6398)

```go
fileResp, err := s.docReaderClient.ReadFromFile(ctx, &proto.ReadFromFileRequest{
    FileContent: contentBytes,
    FileName:    payload.FileName,
    FileType:    payload.FileType,
    ReadConfig: &proto.ReadConfig{
        ChunkSize:        int32(kb.ChunkingConfig.ChunkSize),
        ChunkOverlap:     int32(kb.ChunkingConfig.ChunkOverlap),
        Separators:       kb.ChunkingConfig.Separators,
        EnableMultimodal: payload.EnableMultimodel,
        StorageConfig:    &proto.StorageConfig{...},
        VlmConfig:       vlmConfig,
    },
    RequestId: payload.RequestId,
})
chunks = fileResp.Chunks
```

### 3.2 URL 업로드 처리

**위치**: `internal/application/service/knowledge.go` (라인 6278-6300)

```go
urlResp, err := s.docReaderClient.ReadFromURL(ctx, &proto.ReadFromURLRequest{
    Url:   payload.URL,
    Title: knowledge.Title,
    ReadConfig: &proto.ReadConfig{...},
})
chunks = urlResp.Chunks
```

### 3.3 텍스트 패시지 처리

**위치**: `internal/application/service/knowledge.go` (라인 6312-6332)

```go
chunks := make([]*proto.Chunk, 0, len(payload.Passages))
start, end := 0, 0
for i, p := range payload.Passages {
    end += len([]rune(p))
    chunk := &proto.Chunk{
        Content: p,
        Seq:     int32(i),
        Start:   int32(start),
        End:     int32(end),
    }
    start = end
    chunks = append(chunks, chunk)
}
// DocReader 호출 없이 직접 처리
s.processChunks(ctx, kb, knowledge, chunks)
```

---

## 4. 단계 3: Python DocReader 서비스 - 문서 파싱

### 4.1 gRPC 서비스 진입점

**위치**: `docreader/main.py` (라인 130-191)

#### 4.1.1 ReadFromFile 처리

```python
class DocReaderServicer(docreader_pb2_grpc.DocReaderServicer):
    def ReadFromFile(self, request: ReadFromFileRequest, context):
        # Chunking 설정 생성
        chunking_config = create_chunking_config(request.read_config)
        
        # 파일 파싱
        result = self.parser.parse_file(
            request.file_name, 
            file_type, 
            request.file_content, 
            chunking_config
        )
        
        # Protobuf 변환
        response = ReadResponse(
            chunks=[self._convert_chunk_to_proto(chunk) for chunk in result.chunks]
        )
        return response
```

### 4.2 BaseParser.parse() - 문서 파싱 메인 로직

**위치**: `docreader/parser/base_parser.py` (라인 386-459)

#### 4.2.1 파싱 단계

```python
def parse(self, content: bytes) -> Document:
    # 1. 문서를 텍스트로 변환
    document = self.parse_into_text(content)
    
    # 2. 이미 chunks가 있으면 반환 (일부 파서는 직접 chunks 생성)
    if document.chunks:
        return document
    
    # 3. TextSplitter를 사용하여 텍스트 분할
    splitter = TextSplitter(
        chunk_size=self.chunk_size,
        chunk_overlap=self.chunk_overlap,
        separators=self.separators,
    )
    chunk_str = splitter.split_text(document.content)
    
    # 4. 문자열을 Chunk 객체로 변환
    chunks = self._str_to_chunk(chunk_str)
    
    # 5. 최대 청크 수 제한
    if len(chunks) > self.max_chunks:
        chunks = chunks[:self.max_chunks]
    
    # 6. 다중 모달 처리 (이미지 처리)
    if self.enable_multimodal:
        chunks = self.process_chunks_images(chunks, document.images)
    
    document.chunks = chunks
    return document
```

#### 4.2.2 _str_to_chunk() - 문자열을 Chunk 객체로 변환

**위치**: `docreader/parser/base_parser.py` (라인 461-466)

```python
def _str_to_chunk(self, text: List[Tuple[int, int, str]]) -> List[Chunk]:
    """Convert string to Chunk object"""
    return [
        Chunk(seq=i, content=t, start=start, end=end)
        for i, (start, end, t) in enumerate(text)
    ]
```

**입력**: `List[Tuple[int, int, str]]` - (시작위치, 끝위치, 텍스트) 튜플 리스트
**출력**: `List[Chunk]` - Chunk 객체 리스트

---

## 5. 단계 4: TextSplitter - 텍스트 분할

### 5.1 TextSplitter 개요

**위치**: `docreader/splitter/splitter.py` (라인 31-147)

**주요 기능**:
- 텍스트를 지정된 크기의 청크로 분할
- 보호된 패턴(수식, 이미지, 링크, 테이블 등) 유지
- 헤더 추적 및 컨텍스트 보존
- 오버랩 처리

### 5.2 초기화 및 설정

```python
class TextSplitter(BaseModel, Generic[T]):
    chunk_size: int = 512          # 청크 크기 (토큰/문자)
    chunk_overlap: int = 100       # 청크 오버랩 (토큰)
    separators: List[str] = ["\n", "。", " "]  # 구분자 (우선순위 순)
    protected_regex: List[str] = [  # 보호할 정규식 패턴
        r"\$\$[\s\S]*?\$\$",       # 수식 (LaTeX)
        r"!\[.*?\]\(.*?\)",        # 이미지 (Markdown)
        r"\[.*?\]\(.*?\)",         # 링크 (Markdown)
        r"[ ]*(?:\|[^|\n]*)+\|[\r\n]+\s*(?:\|\s*:?-{3,}:?\s*)+\|[\r\n]+",  # 테이블 헤더
        r"[ ]*(?:\|[^|\n]*)+\|[\r\n]+",  # 테이블 본문
        r"```(?:\w+)[\r\n]+[^\r\n]*",    # 코드 블록
    ]
    len_function: Callable[[str], int] = lambda x: len(x)  # 길이 계산 함수
```

### 5.3 split_text() - 메인 분할 메서드

**위치**: `docreader/splitter/splitter.py` (라인 116-144)

#### 5.3.1 처리 단계

```python
def split_text(self, text: str) -> List[Tuple[int, int, str]]:
    # Step 1: 구분자로 텍스트 분할
    splits = self._split(text)
    
    # Step 2: 보호된 패턴 추출
    protect = self._split_protected(text)
    
    # Step 3: 분할된 텍스트와 보호된 패턴 병합
    splits = self._join(splits, protect)
    
    # 검증: 원본 텍스트 복원 가능 여부 확인
    assert "".join(splits) == text
    
    # Step 4: 오버랩을 고려하여 최종 청크로 병합
    chunks = self._merge(splits)
    
    return chunks  # List[Tuple[start_pos, end_pos, chunk_text]]
```

### 5.4 _split() - 재귀적 텍스트 분할

**위치**: `docreader/splitter/splitter.py` (라인 146-181)

#### 5.4.1 알고리즘

```python
def _split(self, text: str) -> List[str]:
    # 이미 충분히 작으면 그대로 반환
    if self.len_function(text) <= self.chunk_size:
        return [text]
    
    # 구분자 우선순위에 따라 분할 시도
    splits = []
    for split_fn in self._split_fns:  # 구분자별 분할 함수
        splits = split_fn(text)
        if len(splits) > 1:
            break
    
    # 각 분할된 부분을 재귀적으로 처리
    new_splits = []
    for split in splits:
        if self.len_function(split) <= self.chunk_size:
            new_splits.append(split)
        else:
            # 재귀적으로 더 작게 분할
            new_splits.extend(self._split(split))
    
    return new_splits
```

**특징**:
- 구분자 우선순위: `["\n\n", "\n", "。", " "]` 순서로 시도
- 재귀적 분할: `chunk_size`보다 큰 부분은 계속 분할
- 구분자 포함: 분할된 텍스트에 구분자가 포함됨

### 5.5 _split_protected() - 보호된 패턴 추출

**위치**: `docreader/splitter/splitter.py` (라인 299-333)

#### 5.5.1 알고리즘

```python
def _split_protected(self, text: str) -> List[Tuple[int, str]]:
    # 모든 보호 패턴에 대해 매칭 찾기
    matches = [
        (match.start(), match.end())
        for pattern in self._protected_fns
        for match in pattern.finditer(text)
    ]
    
    # 시작 위치로 정렬, 길이 내림차순 (중복 처리)
    matches.sort(key=lambda x: (x[0], -x[1]))
    
    # 중복 제거 및 필터링
    res = []
    def fold(initial: int, current: Tuple[int, int]) -> int:
        if current[0] >= initial:  # 겹치지 않는 경우만
            if current[1] - current[0] < self.chunk_size:
                res.append((current[0], text[current[0]:current[1]]))
        return max(initial, current[1])
    
    list(itertools.accumulate(matches, fold, initial=-1))
    return res  # List[Tuple[position, protected_text]]
```

**보호되는 패턴**:
- 수식: `$$...$$` (LaTeX)
- 이미지: `![alt](url)`
- 링크: `[text](url)`
- 테이블: Markdown 테이블 형식
- 코드 블록: ````language\n...```

### 5.6 _join() - 보호된 패턴과 분할 텍스트 병합

**위치**: `docreader/splitter/splitter.py` (라인 335-407)

#### 5.6.1 알고리즘

```python
def _join(self, splits: List[str], protect: List[Tuple[int, str]]) -> List[str]:
    """
    보호된 패턴이 분할된 텍스트와 섞여있을 수 있으므로,
    보호된 패턴을 별도로 분리하여 유지
    """
    j = 0  # 보호된 패턴 인덱스
    point, start = 0, 0  # 현재 위치 추적
    res = []
    
    for split in splits:
        end = start + len(split)
        cur = split[point - start:]
        
        # 현재 split과 겹치는 보호된 패턴 처리
        while j < len(protect):
            p_start, p_content = protect[j]
            p_end = p_start + len(p_content)
            
            if end <= p_start:
                break  # 다음 split으로
            
            # 보호된 패턴 이전의 텍스트 추가
            if point < p_start:
                local_end = p_start - point
                res.append(cur[:local_end])
                cur = cur[local_end:]
                point = p_start
            
            # 보호된 패턴 자체 추가
            res.append(p_content)
            j += 1
            
            # 보호된 패턴 이후의 텍스트 처리
            if point < p_end:
                local_start = p_end - point
                cur = cur[local_start:]
                point = p_end
            
            if not cur:
                break
        
        # 남은 텍스트 추가
        if cur:
            res.append(cur)
            point = end
        
        start = end
    
    return res
```

**목적**: 보호된 패턴(수식, 테이블 등)이 분할 과정에서 깨지지 않도록 보장

### 5.7 _merge() - 오버랩을 고려한 최종 청크 병합

**위치**: `docreader/splitter/splitter.py` (라인 183-297)

#### 5.7.1 알고리즘 개요

```python
def _merge(self, splits: List[str]) -> List[Tuple[int, int, str]]:
    """
    분할된 텍스트를 최종 청크로 병합
    - chunk_size를 초과하지 않도록
    - chunk_overlap을 유지
    - 헤더 추적 및 컨텍스트 보존
    """
    chunks = []
    cur_chunk = []  # 현재 청크 (start, end, text) 튜플 리스트
    cur_headers, cur_len = "", 0
    cur_start, cur_end = 0, 0
    
    for split in splits:
        cur_end = cur_start + len(split)
        split_len = self.len_function(split)
        
        # 헤더 업데이트
        self.header_hook.update(split)
        cur_headers = self.header_hook.get_headers()
        cur_headers_len = self.len_function(cur_headers)
        
        # 청크 크기 초과 시 새 청크 시작
        if cur_len + split_len + cur_headers_len > self.chunk_size:
            # 이전 청크 저장
            if len(cur_chunk) > 0:
                chunks.append((
                    cur_chunk[0][0],      # 시작 위치
                    cur_chunk[-1][1],     # 끝 위치
                    "".join([c[2] for c in cur_chunk])  # 텍스트
                ))
            
            # 오버랩 유지를 위해 이전 청크에서 일부 제거
            while cur_chunk and (
                cur_len > self.chunk_overlap or
                cur_len + split_len + cur_headers_len > self.chunk_size
            ):
                first_chunk = cur_chunk.pop(0)
                cur_len -= self.len_function(first_chunk[2])
            
            # 헤더를 새 청크 앞에 추가
            if cur_headers and split_len + cur_headers_len < self.chunk_size:
                next_start = cur_chunk[0][0] if cur_chunk else cur_start
                cur_chunk.insert(0, (next_start, next_start, cur_headers))
                cur_len += cur_headers_len
        
        # 현재 split을 청크에 추가
        cur_chunk.append((cur_start, cur_end, split))
        cur_len += split_len
        cur_start = cur_end
    
    # 마지막 청크 저장
    chunks.append((
        cur_chunk[0][0],
        cur_chunk[-1][1],
        "".join([c[2] for c in cur_chunk])
    ))
    
    return chunks
```

#### 5.7.2 오버랩 처리 로직

1. **청크 크기 초과 시**:
   - 현재 청크를 저장
   - 새 청크 시작

2. **오버랩 유지**:
   - 이전 청크의 마지막 부분을 새 청크에 포함
   - `chunk_overlap` 크기만큼 유지
   - `chunk_size`를 초과하지 않도록 조정

3. **헤더 추적**:
   - 문서의 헤더 구조 추적
   - 각 청크 앞에 관련 헤더 추가 (컨텍스트 보존)

**예시**:
```
원본 텍스트: "Section 1\nContent A\nContent B\nSection 2\nContent C"

Chunk 1: "Section 1\nContent A\nContent B" (0-30)
Chunk 2: "Section 1\nContent B\nSection 2\nContent C" (20-50)
         ↑ 오버랩 부분
```

---

## 6. 단계 5: 다중 모달 처리 (이미지 처리)

### 6.1 process_chunks_images() - 이미지 처리

**위치**: `docreader/parser/base_parser.py` (라인 932-1007)

#### 6.1.1 처리 흐름

```python
def process_chunks_images(
    self, chunks: List[Chunk], image_map: Dict[str, str] = {}
) -> List[Chunk]:
    """
    모든 Chunk의 이미지를 동시에 처리
    - asyncio를 사용한 비동기 처리
    - Semaphore로 동시성 제어
    """
    # 비동기 처리 함수
    async def process_all_chunks():
        semaphore = asyncio.Semaphore(self.max_concurrent_tasks)
        
        async def process_with_limit(chunk, idx, total):
            async with semaphore:
                return await self.process_chunk_images_async(
                    chunk, idx, total, image_map
                )
        
        # 모든 Chunk에 대해 태스크 생성
        tasks = [
            process_with_limit(chunk, idx, len(chunks))
            for idx, chunk in enumerate(chunks)
        ]
        
        # 동시 실행
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # 예외 처리
        processed_chunks = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.error(f"Error processing Chunk {i + 1}: {str(result)}")
                processed_chunks.append(chunks[i])  # 원본 유지
            else:
                processed_chunks.append(result)
        
        return processed_chunks
    
    # 이벤트 루프 실행
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    processed_chunks = loop.run_until_complete(process_all_chunks())
    
    return processed_chunks
```

### 6.2 process_chunk_images_async() - 개별 Chunk 이미지 처리

**위치**: `docreader/parser/base_parser.py` (라인 800-930)

#### 6.2.1 처리 단계

```python
async def process_chunk_images_async(
    self, chunk: Chunk, idx: int, total: int, image_map: Dict[str, str]
) -> Chunk:
    """
    단일 Chunk 내의 이미지 처리
    1. 이미지 참조 추출
    2. 이미지 다운로드 및 저장
    3. OCR 처리
    4. Caption 생성 (VLM)
    5. 이미지 정보를 Chunk에 추가
    """
    # 1. Chunk 텍스트에서 이미지 참조 추출
    images = extract_images_from_chunk(chunk.content)
    
    if not images:
        return chunk
    
    chunk_images = []
    
    for img_ref in images:
        # 2. 이미지 다운로드 및 저장
        image_url = await self.download_and_store_image(img_ref, image_map)
        
        # 3. OCR 처리
        ocr_text = await self.process_image_ocr(image_url)
        
        # 4. Caption 생성 (VLM)
        caption = await self.process_image_caption(image_url)
        
        # 5. 이미지 정보 구성
        image_info = {
            "cos_url": image_url,
            "original_url": img_ref,
            "ocr_text": ocr_text,
            "caption": caption,
            "start": chunk.start,
            "end": chunk.end,
        }
        chunk_images.append(image_info)
    
    # Chunk에 이미지 정보 추가
    chunk.images = chunk_images
    return chunk
```

#### 6.2.2 이미지 처리 세부사항

1. **이미지 참조 추출**:
   - Markdown 형식: `![alt](url)`
   - HTML 형식: `<img src="url">`
   - 정규식으로 추출

2. **이미지 다운로드 및 저장**:
   - 원본 이미지 다운로드
   - COS (Cloud Object Storage)에 업로드
   - 영구 URL 생성

3. **OCR 처리**:
   - PaddleOCR 또는 다른 OCR 엔진 사용
   - 이미지에서 텍스트 추출

4. **Caption 생성**:
   - VLM (Vision Language Model) 사용
   - 이미지 설명 생성

---

## 7. 단계 6: Go 서비스 - Chunk 저장 및 처리

### 7.1 processChunks() - Chunk 처리 메인 로직

**위치**: `internal/application/service/knowledge.go` (라인 1025-1442)

#### 7.1.1 초기화 및 검증

```go
func (s *knowledgeService) processChunks(ctx context.Context,
    kb *types.KnowledgeBase, knowledge *types.Knowledge, chunks []*proto.Chunk,
    opts ...ProcessChunksOptions,
) {
    // 1. Embedding 모델 조회
    embeddingModel, err := s.modelService.GetEmbeddingModel(ctx, kb.EmbeddingModelID)
    
    // 2. 기존 데이터 정리 (멱등성)
    s.chunkService.DeleteChunksByKnowledgeID(ctx, knowledge.ID)
    retrieveEngine.DeleteByKnowledgeIDList(...)
    s.graphEngine.DelGraph(...)
}
```

#### 7.1.2 Chunk 객체 생성

**위치**: `internal/application/service/knowledge.go` (라인 1140-1256)

```go
insertChunks := make([]*types.Chunk, 0, len(chunks)+imageChunkCount)

for _, chunkData := range chunks {
    // 1. 메인 텍스트 Chunk 생성
    textChunk := &types.Chunk{
        ID:              uuid.New().String(),
        TenantID:        knowledge.TenantID,
        KnowledgeID:     knowledge.ID,
        KnowledgeBaseID: knowledge.KnowledgeBaseID,
        Content:         chunkData.Content,
        ChunkIndex:      int(chunkData.Seq),
        IsEnabled:       true,
        StartAt:         int(chunkData.Start),
        EndAt:           int(chunkData.End),
        ChunkType:       types.ChunkTypeText,
    }
    insertChunks = append(insertChunks, textChunk)
    
    // 2. 이미지 정보 처리
    if len(chunkData.Images) > 0 {
        var chunkImages []types.ImageInfo
        
        for i, img := range chunkData.Images {
            imageInfo := types.ImageInfo{
                URL:         img.Url,
                OriginalURL: img.OriginalUrl,
                StartPos:    int(img.Start),
                EndPos:      int(img.End),
                OCRText:     img.OcrText,
                Caption:     img.Caption,
            }
            chunkImages = append(chunkImages, imageInfo)
            
            // 3. OCR Chunk 생성 (OCR 텍스트가 있는 경우)
            if img.OcrText != "" {
                ocrChunk := &types.Chunk{
                    ID:              uuid.New().String(),
                    TenantID:        knowledge.TenantID,
                    KnowledgeID:     knowledge.ID,
                    KnowledgeBaseID: knowledge.KnowledgeBaseID,
                    Content:         img.OcrText,
                    ChunkIndex:      maxSeq + i*100 + 1,
                    ChunkType:       types.ChunkTypeImageOCR,
                    ParentChunkID:   textChunk.ID,
                    ImageInfo:       string(imageInfoJSON),
                }
                insertChunks = append(insertChunks, ocrChunk)
            }
            
            // 4. Caption Chunk 생성 (Caption이 있는 경우)
            if img.Caption != "" {
                captionChunk := &types.Chunk{
                    ID:              uuid.New().String(),
                    TenantID:        knowledge.TenantID,
                    KnowledgeID:     knowledge.ID,
                    KnowledgeBaseID: knowledge.KnowledgeBaseID,
                    Content:         img.Caption,
                    ChunkIndex:      maxSeq + i*100 + 2,
                    ChunkType:       types.ChunkTypeImageCaption,
                    ParentChunkID:   textChunk.ID,
                    ImageInfo:       string(imageInfoJSON),
                }
                insertChunks = append(insertChunks, captionChunk)
            }
        }
        
        // 5. 텍스트 Chunk에 이미지 정보 추가
        imageInfoJSON, _ := json.Marshal(chunkImages)
        textChunk.ImageInfo = string(imageInfoJSON)
    }
}
```

#### 7.1.3 Chunk 순서 정렬 및 관계 설정

```go
// Chunk 인덱스로 정렬
sort.Slice(insertChunks, func(i, j int) bool {
    return insertChunks[i].ChunkIndex < insertChunks[j].ChunkIndex
})

// 텍스트 Chunk만 필터링
textChunks := make([]*types.Chunk, 0, len(chunks))
for _, chunk := range insertChunks {
    if chunk.ChunkType == types.ChunkTypeText {
        textChunks = append(textChunks, chunk)
    }
}

// 텍스트 Chunk 간 순차 관계 설정
for i, chunk := range textChunks {
    if i > 0 {
        textChunks[i-1].NextChunkID = chunk.ID
    }
    if i < len(textChunks)-1 {
        textChunks[i+1].PreChunkID = chunk.ID
    }
}
```

#### 7.1.4 IndexInfo 생성

```go
indexInfoList := make([]*types.IndexInfo, 0, len(insertChunks))
for _, chunk := range insertChunks {
    indexInfoList = append(indexInfoList, &types.IndexInfo{
        Content:         chunk.Content,
        SourceID:        chunk.ID,
        SourceType:      types.ChunkSourceType,
        ChunkID:         chunk.ID,
        KnowledgeID:     knowledge.ID,
        KnowledgeBaseID: knowledge.KnowledgeBaseID,
    })
}
```

#### 7.1.5 데이터베이스 저장

```go
// Chunk 저장
if err := s.chunkService.CreateChunks(ctx, insertChunks); err != nil {
    knowledge.ParseStatus = types.ParseStatusFailed
    knowledge.ErrorMessage = err.Error()
    s.repo.UpdateKnowledge(ctx, knowledge)
    return
}

// Embedding 생성 및 인덱싱
err = retrieveEngine.BatchIndex(ctx, embeddingModel, indexInfoList)
if err != nil {
    // 실패 시 롤백
    s.chunkService.DeleteChunksByKnowledgeID(ctx, knowledge.ID)
    retrieveEngine.DeleteByKnowledgeIDList(...)
    return
}

// 성공 시 상태 업데이트
knowledge.ParseStatus = types.ParseStatusCompleted
knowledge.EnableStatus = "enabled"
s.repo.UpdateKnowledge(ctx, knowledge)
```

---

## 8. 주요 설정 파라미터

### 8.1 Chunking 설정

| 파라미터 | 기본값 | 설명 |
|---------|-------|------|
| `ChunkSize` | 512 | 청크 크기 (토큰/문자) |
| `ChunkOverlap` | 100 | 청크 간 오버랩 크기 |
| `Separators` | `["\n", "。", " "]` | 텍스트 구분자 (우선순위 순) |

### 8.2 다중 모달 설정

| 파라미터 | 설명 |
|---------|------|
| `EnableMultimodal` | 다중 모달 처리 활성화 여부 |
| `VlmConfig` | VLM (Vision Language Model) 설정 |
| `StorageConfig` | 이미지 저장소 설정 |

---

## 9. 에러 처리 및 재시도

### 9.1 DocReader 서비스 에러

- **gRPC 호출 실패**: Asynq 자동 재시도
- **최대 재시도 횟수 도달**: `ParseStatus = "failed"`로 설정

### 9.2 Chunk 처리 에러

- **Embedding 생성 실패**: Chunk 및 인덱스 데이터 정리 후 상태 업데이트
- **저장 실패**: 롤백 처리

---

## 10. 성능 최적화

### 10.1 Python 서비스

- **병렬 이미지 처리**: `asyncio`를 사용한 동시 처리
- **Semaphore 제어**: 동시성 제한으로 리소스 관리

### 10.2 Go 서비스

- **배치 처리**: 여러 Chunk를 한 번에 저장
- **비동기 작업**: Asynq를 사용한 비동기 처리

---

## 11. 참고 자료

- Chunking 클래스 정리: `docs/chunking_embedding_classes.md`
- 데이터 스키마: `docs/chunking_embedding_data_schema.md`
- BaseParser: `docreader/parser/base_parser.py`
- TextSplitter: `docreader/splitter/splitter.py`
- ProcessDocument: `internal/application/service/knowledge.go:6163`
- processChunks: `internal/application/service/knowledge.go:1025`
