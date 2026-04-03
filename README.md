# Quiz Game MVP

FastAPI 백엔드와 React + Vite 프론트엔드를 Docker Compose로 함께 띄우는 실시간 퀴즈 로비 MVP입니다.

## 실행

```bash
docker compose up --build
```

## 주소

- Frontend: http://localhost:5173
- Backend API docs: http://localhost:8000/docs

## 현재 포함된 기능

- 인메모리 회원가입 / 로그인
- WebSocket 기반 로비 방 목록 동기화
- 방 생성 / 방 참가
- 방장 단독 시작
- 방 시작 시 문제 생성
- 인메모리 방 상태 저장

## AI 문제 생성

- 기본값은 로컬 fallback 문제 생성입니다.
- `OPENAI_API_KEY`를 백엔드 컨테이너에 주입하면 OpenAI Responses API 호출을 시도합니다.
- 호출 실패 시 fallback 문제로 자동 전환됩니다.

## 다음 단계

- 방 내부 WebSocket 이벤트 분리
- 답 제출 / 점수 계산
- 라운드 진행과 타이머 처리
- 영구 사용자/전적 저장소 추가
