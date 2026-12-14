<a id="readme-top"></a>

<div align="center">
  <img src="assets/banner.jpg" alt="Snowlit: 달빛 아래 눈빛으로 책을 읽는 학자와 반딧불이">
  <p>LaTeX로 논문을 쓰는 연구자를 위한, 내 컴퓨터에서 도는 AI 논문 리더와 정확한 BibTeX 라이브러리.</p>
  <p>
    <a href="https://github.com/jaein4722/snowlit/releases"><img src="https://img.shields.io/github/v/release/jaein4722/snowlit?include_prereleases&style=flat-square" alt="Release"></a>
    <a href="https://github.com/jaein4722/snowlit/actions/workflows/release.yml"><img src="https://img.shields.io/github/actions/workflow/status/jaein4722/snowlit/release.yml?style=flat-square&label=build" alt="Build"></a>
    <img src="https://img.shields.io/badge/python-3.10%2B-111111?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
    <img src="https://img.shields.io/badge/macOS-tested-111111?style=flat-square&logo=apple" alt="macOS tested">
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0--or--later-blue?style=flat-square" alt="AGPL-3.0-or-later"></a>
  </p>
  <p>
    <a href="#설치">설치</a>
    ·
    <a href="https://github.com/jaein4722/snowlit/issues">버그 신고</a>
    ·
    <a href="https://github.com/jaein4722/snowlit/issues">기능 제안</a>
    ·
    <a href="README.md">English</a>
  </p>
</div>

> [!NOTE]
> **Snowlit은 초기 프로토타입(0.2)이에요.** macOS·Windows·Linux용 데스크톱 앱(또는 브라우저로 여는 Python
> 패키지)으로 쓰고, 화면은 한국어와 영어예요. 주로 macOS에서 써 봤고, Windows·Linux는 자동 점검과 Windows PC 한
> 대에서 확인했어요.

Snowlit은 내 컴퓨터에서 돌고, 논문을 내가 고른 폴더에 평범한 파일로 보관하고, 내가 이미 쓰는 AI(ChatGPT
요금제, Claude, API 키, 로컬 모델)로 논문을 비춰요. 두 가지를 위해 만들었어요.

- **언제나 정확한 BibTeX.** 서지 정보는 AI가 아니라 dblp·Crossref·arXiv에서 가져오고, 모든 항목을 코드가
  같은 형식으로 만들어요.
- **어려운 논문 읽기.** 요약, 설명, 번역, 논문 전체에 대한 질문(페이지 근거 포함)을, AI 논문 리더를 써 봤다면
  익숙한 화면에서 해요.

## 설치

### 데스크톱 앱

내 OS에 맞는 파일을 받아 설치하세요. 앱은 새 버전을 스스로 받아 다시 시작할지 물어봐요(설정 → 업데이트).

- **macOS** (Apple 실리콘, macOS 14 이상): [Snowlit-macos-arm64.dmg](https://github.com/jaein4722/snowlit/releases/latest/download/Snowlit-macos-arm64.dmg)를 열고
  Snowlit을 응용 프로그램 폴더로 끌어다 놓아요. Apple 공증을 받은 앱이에요.
- **Windows** (10·11, x64): [설치 파일](https://github.com/jaein4722/snowlit/releases/latest/download/Snowlit-windows-x64-setup.exe)(관리자 권한 없이 사용자별로 설치) 또는
  [포터블 zip](https://github.com/jaein4722/snowlit/releases/latest/download/Snowlit-windows-x64-portable.zip). Windows 인증서로 서명하지 않아서 "Windows의 PC 보호" 창이 뜨면
  **추가 정보 → 실행**을 누르세요.
- **Linux** (x86_64): [AppImage](https://github.com/jaein4722/snowlit/releases/latest/download/Snowlit-linux-x86_64.AppImage)(실행 권한을 주고 실행, Ubuntu는 `libfuse2` 필요)
  또는 [.deb](https://github.com/jaein4722/snowlit/releases/latest/download/snowlit-linux-amd64.deb)(`sudo apt install ./snowlit-linux-amd64.deb`, Ubuntu 22.04 이상).

파일 확인값은 릴리스의 `SHA256SUMS`에 있어요.

### Python 패키지 (서버·MCP·개발용)

화면 없는 서버에서 돌리거나 MCP(`snowlit mcp`)를 쓰려면 [uv](https://docs.astral.sh/uv/getting-started/installation/)로
설치해요(`pipx install`에 같은 주소를 줘도 돼요).

```bash
uv tool install "git+https://github.com/jaein4722/snowlit#subdirectory=backend"
snowlit                     # Snowlit을 켜고 브라우저로 열어요
```

- 처음 열면 시작 안내가 나와요. **AI 연결하기**로 ChatGPT에 로그인하고, 위 칸에 arXiv 주소나 DOI를 붙여
  넣으면 돼요.
- 언제든 `snowlit`을 다시 실행하면 돼요. 이미 켜져 있으면 브라우저만 열어요. 업데이트는 `uv tool upgrade snowlit`이에요.
- Python 3.10 이상이 필요해요. 화면은 빌드된 상태로 들어 있어서 Node.js는 필요 없어요.
- 라이브러리 폴더 기본값은 `~/SnowlitLibrary`예요. 다른 곳을 쓰려면 `snowlit --library ~/경로`, 브라우저 없이
  켜려면 `snowlit --no-browser`로 실행하세요. `--library`, `--token` 옵션과 `SNOWLIT_LIBRARY`, `SNOWLIT_TOKEN` 환경 변수는
  해당 실행에만 적용돼요. 설정을 저장해도 기존에 저장한 폴더와 토큰은 유지돼요.
- 설정은 OS의 앱 설정 폴더에 저장돼요(macOS `~/Library/Application Support/Snowlit`, Windows
  `%APPDATA%\Snowlit`, Linux `~/.config/snowlit`). API 키와 로그인 정보는 OS 보안 저장소(키체인, 자격 증명
  관리자, Secret Service)에 들어가요. 토큰 사용량 기록(`usage.jsonl`, 합계는 설정 → AI)도 이 폴더에 있어요.
  라이브러리 폴더와 따로 있어서 동기화되지 않아요. 예전 버전의
  `~/.config/snowlit`는 처음 실행할 때 한 번 복사하고 그대로 둬요.

## 데스크톱 앱 직접 빌드하기

데스크톱 앱의 소스는 `desktop/`에 있어요. macOS는 Apple 실리콘 Mac과 macOS 14 이상, Windows는 관리자 권한 없이 설치하는 사용자별 설치 파일
(WebView2 사용), Linux는 `.deb`와 AppImage(WebKitGTK 4.1)예요. 브라우저를 따로 넣지 않고 OS에 들어 있는 웹뷰로 같은 화면을 보여줘요.

앱이 곧 서버예요:
- 설정의 포트에서 Snowlit 서버를 켜고, 이미 켜져 있으면 그 서버를 그대로 써요.
- 앱을 끄면 앱이 직접 켠 서버만 꺼요.
- 브라우저 탭과 확장 프로그램은 지금처럼 같은 서버에 붙어요.
- GitHub 릴리스에서 스스로 업데이트해요. 새 버전을 받아 두고, 다시 시작할지 물어봐요(설정에서 끌 수 있어요).

macOS 앱은 Apple 실리콘 Mac, macOS 14 이상에서 돌아요. 직접 빌드하려면 Python 3.10 이상, Node.js,
Rust([rustup](https://rustup.rs))가 필요해요:

```bash
cd desktop
npm install
npm run sidecar     # 서버를 PyInstaller로 묶어 desktop/out/sidecar에 만들어요
npm run build       # desktop/src-tauri/target/release/bundle/macos에 Snowlit.app이 생겨요
```

`npm run dev`는 번들 없이 앱을 바로 띄워요(서버는 `npm run sidecar`로 만든 것을 써요). 패키징한 서버 대신
백엔드 소스를 쓰려면 소스가 설치된 Python(`backend/`에서 `pip install -e`)을 지정하세요:
`SNOWLIT_DESKTOP_PYTHON="$PWD/../backend/.venv/bin/python" npm run dev`.

서버 기록은 앱의 로그 폴더에 남아요(macOS: `~/Library/Logs/com.leejaein.Snowlit/server.log`, Windows:
`%LOCALAPPDATA%\com.leejaein.Snowlit\logs`, Linux: `~/.local/share/com.leejaein.Snowlit/logs`).

다른 Mac에서도 돌아가는 빌드를 만들려면 예전 macOS용으로 빌드된 Python을 써야 해요. python.org 설치판이나
`uv python install 3.15`로 받은 Python이면 돼요. Homebrew Python은 빌드한 그 macOS 버전에서만 돌아요.
`scripts/build_macos.py`가 묶인 바이너리가 모두 macOS 14에서 도는지 확인하고, Developer ID와 hardened
runtime으로 서명해요. `--notarize`를 주면 공증까지 해요. 공증 자격 증명은 한 번만
`xcrun notarytool store-credentials snowlit`로 저장해 두면 돼요(릴리스는 `release.yml`이 대신 서명·공증해요):

```bash
APPLE_SIGNING_IDENTITY="Developer ID Application: <이름> (<팀>)" \
  python3 desktop/scripts/build_macos.py --python ~/.local/share/uv/python/cpython-3.15.2-macos-aarch64-none/bin/python3.15
```

## 기능

**논문에 그대로 붙여 넣는 서지 정보**
- arXiv 번호·주소, DOI, PDF 링크나 파일로 가져와요. Chrome 확장 프로그램은 보고 있는 페이지를 가져와요.
- dblp(학회·저널판 우선) → Crossref → arXiv 순서로 찾아요. 제목과 저자가 확실히 맞을 때만 자동으로 받아들이고,
  애매하면 후보로 보여 줘요.
- 한 가지 형식에 프리셋(Compact, Standard, Extended, Custom), pdfLaTeX에서 깨지지 않는 Classic BibTeX 악센트,
  제목 속 약어 보호. 실제 BibTeX 스타일로 컴파일해 확인했어요.
- 인용 키는 한 번 정해지면 바뀌지 않아요. 프리프린트를 출판본으로 바꿀 때도 그대로예요.
- 이미 쓰고 있는 `.bib`을 가져올 수 있어요: 항목마다 어떻게 될지(새 논문·출처에서 찾음, 새 논문·적힌 그대로,
  같은 키나 다른 키로 이미 라이브러리에 있음, 충돌) 먼저 보여 주고, 내 인용 키를 그대로 지키며, 내가 고르지 않으면
  키를 바꾸지 않아요.
- 폴더, 휴지통, 폴더나 전체 라이브러리 `.bib` 내보내기.

**논문 읽기**
- 3줄 요약·상세 요약, 논문 전체에 대한 질문. 답변 속 `[p.3]`을 누르면 그 페이지로 가요.
- 본문 드래그 → 설명·번역·질문·하이라이트(4색)·복사. 번역은 메모로 남아요.
- 문단에 마우스를 올려 번역 보기, 논문 전체를 번역해 PDF 옆에 Markdown 파일로 저장. 그림·표 캡처 후 질문.
- AI 하이라이트: 기여·방법·결과·한계 문장을 골라 칠해요. 본문에 실제로 없는 문장은 버려요.
- 인용 카드: 본문의 `[12]`나 `(Kirillov et al., 2023)`를 누르면 서지 엔진으로 확인한 카드가 떠요. BibTeX 복사,
  라이브러리에 추가, 참고문헌 위치로 이동. 그림·표·절 링크에 마우스를 올리면 미리 보여 줘요.
- 수식: 본문 수식에 마우스를 올리면 **fx** 버튼이 떠요. 누르면 LaTeX로 옮기고, 미리보기로 대조하고 고쳐서
  복사해요. 기본으로 가장 가벼운 ChatGPT 모델을 써요.
- 목차, 논문별로 마지막 읽던 위치 기억.

**내가 고른 AI**
- ChatGPT 로그인(Plus·Pro 요금제), Claude Code CLI, Anthropic API, OpenRouter, OpenAI 호환 엔드포인트(Ollama,
  vLLM, LM Studio 등). 기능마다 다른 AI를 고를 수 있어요.
- `snowlit mcp`로 Claude Code·Codex 같은 코딩 에이전트가 내 라이브러리를 검색하고 읽고 요약할 수 있어요.

## AI 연결 (설정 → AI 연결)

| 연결 | 준비할 것 |
|---|---|
| `codex` | **ChatGPT로 계속하기**로 로그인해요. ChatGPT Plus·Pro 요금제 사용량으로 써요. CLI 설치나 API 키는 필요 없어요. 모델과 추론 강도를 고를 수 있어요. |
| `codex-light` | 같은 ChatGPT 로그인으로, 계정에서 가장 가벼운 모델을 낮은 추론 강도로 써요. 수식 인식의 기본값이에요. |
| `claude` | Claude Code CLI(`claude`)가 설치되어 로그인된 상태. 기본으로 **가볍게 실행**이 켜져 있어요(짧은 시스템 프롬프트, 도구·MCP 끔). |
| `anthropic` | Anthropic API 키. 설정에 붙여 넣거나 `ANTHROPIC_API_KEY` 환경 변수로 넣어요. |
| `openrouter` | OpenRouter API 키(`OPENROUTER_API_KEY`). 원하는 모델 ID를 넣어요. |
| `openai` / 직접 추가 | OpenAI 호환 엔드포인트면 무엇이든 돼요(Ollama `http://127.0.0.1:11434/v1` 등). |

<details>
<summary>ChatGPT 로그인에 대해</summary>

- OpenAI가 공개한 **Sign in with ChatGPT** 방식이에요(로컬에서 돌리는 개인·오픈소스 앱용). 요청은 공개
  Responses API(`api.openai.com/v1/responses`)로 가요.
- 로그인 정보는 OS 보안 저장소(키체인, 자격 증명 관리자, Secret Service)에 저장돼요. 보안 저장소가 없는
  환경(화면 없는 Linux 서버 등)에서는 설정 폴더의 `secrets.json`에 소유자만 읽을 수 있게 저장돼요. 라이브러리
  폴더로는 가지 않아요.
- 사용량은 ChatGPT 요금제에서 빠져요. [ChatGPT 설정 → 사용량](https://chatgpt.com/settings/usage)에서 확인하고
  앱별 한도를 정할 수 있어요.
- 브라우저와 Snowlit 서버가 다른 컴퓨터라면(홈서버 등), 허용한 뒤 뜨는 "연결할 수 없음" 페이지의 주소를 통째로
  복사해 설정에 붙여 넣으면 로그인이 끝나요.
</details>

<details>
<summary>연결 다듬기</summary>

- 연결마다 준비 상태가 보여요(로그인 필요, 환경 변수 없음, 명령 없음 등). 줄을 누르면 세부 설정이 열려요.
- **＋ 연결 추가**로 같은 종류를 여러 개 두고 설정만 다르게 할 수 있어요(예: 빠른 번역용 `codex-fast`).
- **사용자 정의 명령**: 프롬프트를 표준입력으로 받아 답을 표준출력으로 내는 명령이면 무엇이든 돼요(예:
  `ollama run {model}`).
- **테스트** 버튼은 저장하지 않은 설정으로도 짧은 요청을 보내서 응답 시간을 보여 줘요.
- AI 설정의 **판단 API**(선택, 기본은 꺼짐): OpenRouter Decisions(Jev, Gemini Decision 1 등) 또는 OpenAI
  Decisions(`gpt-6-luna`)로, 애매한 dblp 후보와 출판본 후보를 확률로 확인하거나 질문 난이도에 따라 가벼운
  모델과 강한 모델로 나눠 보내요. 확인과 배정에 API를 따로 고를 수 있어요. 확률이 높아도 저자와 식별자가 맞아야
  받아들이고, 답은 BibTeX에 쓰이지 않아요. 켜 두면 BibTeX 패널과 라이브러리 목록에 **확인 필요**가 떠요. 코드가
  제목으로 하나를 정한 항목은 "<모델>로 확인" 또는 "그대로 두기", 이 논문일 수 있는 dblp 기록이 여러 개면 그
  목록에서 "이걸로 쓰기" 또는 "<모델>에게 고르게 하기"를 고를 수 있어요. 모든 일치를 자동으로 확인하거나 여러
  후보 중에서 자동으로 고르게 하는 설정도 있어요(기본은 꺼짐). 논문 자신의 DOI나 arXiv ID로 정해진 항목은 묻지
  않아요. 직접 고른 기록("이걸로 쓰기", "그대로 두기", 직접 맡긴 모델의 선택)은 인용 키처럼 다시 찾아도 그대로
  남고, 새로 찾은 다른 기록은 목록에만 보여 줘요. "처음부터 다시 찾기"를 누르면 그 선택을 지워요.
</details>

## 서지 정보가 정확한 이유

1. 찾는 순서는 **dblp(학회·저널판) → Crossref(DOI) → dblp의 arXiv판 → arXiv**예요. 제목이 93% 이상 일치하고
   저자가 맞아야만 자동으로 받아들여요. dblp는 공식 SPARQL 서비스로 찾아요.
2. 찾은 정보(저자 순서, 학회, 쪽수, DOI 등)로 **항상 같은 형식의 BibTeX**를 만들고, 출처를 함께 저장해요. LLM은
   쓰지 않아요. 형식 규칙은 [docs/CITATION_ENGINE.md](docs/CITATION_ENGINE.md)에 있어요.
3. 프리프린트는 **출판본 확인**으로 학회·저널판이 생겼는지 찾고, 있으면 한 번에 바꿔요. 인용 키는 그대로예요.
4. 목록마다 상태 배지가 붙어요(`DBLP 확인`, `DOI 확인`, `arXiv`, `직접 입력`, `서지 미확인` 등). 출처에 연결하지
   못하면 "못 찾음"과 구분해서 이유를 보여 줘요.
5. **AI는 서지를 고칠 수 없어요.** 고쳐 달라는 요청은 모델을 부르기 전에 거절하고, 서지 파일은 코드 한 곳에서만
   써요. 파일을 직접 고쳐도 쓰이지 않아요. 자세한 내용은
   [docs/BIB_GUARDRAILS.md](docs/BIB_GUARDRAILS.md)에 있어요.

## 내 데이터

- 모든 것이 내 컴퓨터에 있어요. 논문마다 폴더 하나(JSON 파일들 + PDF)로 저장돼서, 라이브러리를 Google Drive·
  Dropbox·iCloud 폴더에 두고 여러 컴퓨터에서 동기화할 수 있어요.
- 데이터를 받는 곳은 내가 고른 AI와 서지 출처(dblp, Crossref, arXiv)뿐이에요. 계정, 서버, 분석 도구는 없어요.

<details>
<summary>동기화 폴더와 홈서버</summary>

**Google Drive / Dropbox / iCloud 폴더**

```bash
snowlit --library "~/Library/CloudStorage/GoogleDrive-내계정/My Drive/Snowlit"
```

기기끼리 서로 다른 논문을 고치면 충돌하지 않아요. 같은 논문을 두 기기에서 동시에 고치면 나중에 저장한 쪽이
이겨요.

**자체 서버 (홈서버 등)**

```bash
snowlit --host 0.0.0.0 --token 긴-임의-문자열
# 또는 Docker: cd backend && docker build -t snowlit . && docker run -d -p 8765:8765 -e SNOWLIT_TOKEN=... -v ~/snowlit-library:/data -v ~/snowlit-config:/config snowlit
```

- 다른 기기에서 `http://서버주소:8765`를 열고 토큰을 입력해요. 확장 프로그램에서 원격 서버에 연결하려면 HTTPS 주소가 필요해요.
- 인터넷에 직접 노출하지 말고 Tailscale 같은 VPN이나 HTTPS 리버스 프록시 뒤에 두세요.
- 토큰 없이 실행하면 서버는 `localhost`에서만 응답해요.
</details>

## Chrome 확장 프로그램

1. [snowlit-extension.zip](https://github.com/jaein4722/snowlit/releases/latest/download/snowlit-extension.zip)을
   내려받아 압축을 풀고, `chrome://extensions` → **개발자 모드** 켜기 → **압축해제된 확장 프로그램 로드** → 푼 폴더
   선택. Snowlit 설정 화면에도 같은 안내가 있어요. 아직 자동으로 업데이트되지 않아요.
2. 확장 아이콘에서 폴더를 고르고 **가져와서 열기**. 단축키는 `Alt+Shift+F`, 링크 우클릭 메뉴는 **Snowlit으로
   가져오기**예요.
3. 학교 인증이 필요한 PDF는 브라우저에서 내 로그인 상태로 받아서 서버로 올려요. 직접 PDF를 가져올 때
   해당 사이트의 권한을 요청해요. 주소가 바뀌는 링크라면 최종 PDF를 연 뒤 다시 시도하세요.
   내 컴퓨터에 있는 PDF(`file://` 탭)는 확장 프로그램으로 가져올 수 없어요. Snowlit의 **PDF 업로드**를 쓰세요.
4. 확장 프로그램에서 HTTP는 `localhost`와 `127.0.0.1`만 사용할 수 있어요. 원격 서버를 쓴다면 **서버 설정**에
   HTTPS 주소를 저장하고 그 서버에 대한 접근을 허용하세요. Chrome의 확장 프로그램 사이트 액세스 설정에서
   허용한 권한을 취소할 수 있어요.
5. 확장 프로그램은 토큰을 브라우저 세션 동안만 기억해요. 업데이트하면 기존 Chrome 동기화 토큰은 삭제돼요.
   필요할 때 **서버 설정**에 다시 입력하세요. 보호된 웹 리더에서도 별도로 토큰을 요청할 수 있어요.

## AI 에이전트에서 쓰기 (MCP)

```bash
uv tool install --force "snowlit[mcp] @ git+https://github.com/jaein4722/snowlit#subdirectory=backend"
claude mcp add snowlit -- "$(which snowlit)" mcp       # 예: Claude Code. Snowlit이 켜져 있어야 해요
```

- 라이브러리 검색, 페이지별 본문 읽기, BibTeX 복사, 참고문헌 확인, 논문 카드(메타데이터 + BibTeX + 요약 +
  하이라이트) 도구를 줘요.
- 서버 주소가 기본값과 다르면 `snowlit mcp --url http://127.0.0.1:포트`, 토큰을 쓰면 `--token`을 붙여요.
- 서지를 고치거나 논문을 지우는 도구는 없어요. AI를 쓰는 도구(요약, 하이라이트, 질문)는 요청할 때만 실행돼요.

## 자주 묻는 질문

<details>
<summary>Zotero나 다른 AI 논문 리더와 뭐가 다른가요?</summary>

Zotero는 본격적인 참고문헌 관리 프로그램이고, AI 논문 리더는 읽기를 도와줘요. Snowlit은 LaTeX로 논문을 쓰는
사람을 위해 그 사이에 있어요. 내가 고른 AI로 읽고, 손으로 고칠 필요 없는 BibTeX를 만들고, 라이브러리는 내
디스크의 파일일 뿐이에요.
</details>

<details>
<summary>비용이 드나요?</summary>

Snowlit 자체는 무료예요. AI 사용료는 연결한 서비스에서 나가고, ChatGPT 요금제로 쓰면 추가 비용은 없어요. 서지
조회는 무료예요.
</details>

<details>
<summary>알려진 한계는요?</summary>

- 하이라이트 위치가 일부 PDF 글꼴에서 몇 글자 밀려 보일 수 있어요.
- Windows·Linux는 자동 점검(설치·실행·논문 가져오기·종료)과 Windows PC 한 대에서만 확인했어요.
- Word용 인용(CSL)은 지원하지 않아요. BibTeX와 LaTeX 중심이에요.
</details>

## 이름에 대해

**Snowlit**은 snow(눈)와 lit(빛을 받아 밝혀진)을 합친 말로, "눈빛에 비친"이라는 뜻이에요. 스스로 빛나는 게
아니라 다른 빛을 받아 환해진 상태를 말해요.

이름은 **형설지공(螢雪之功)**에서 왔어요. 가난한 차윤(車胤)은 여름이면 반딧불이 수십 마리를 주머니에 모아 그
빛으로 밤새 책을 읽었고(《진서》), 손강(孫康)은 겨울밤 하얀 눈에 비친 빛으로 책을 읽었다고 전해져요. 고생을
하면서도 부지런히 공부하는 자세를 뜻하는 말이에요. Snowlit은 그중 손강의 눈빛에서 왔어요.

- **밤새 논문을 읽는 사람을 위한 도구.** 등잔 기름 대신 눈빛을 빌려 읽던 학자처럼, 오늘의 연구자는 AI의 도움을
  빌려 어려운 논문을 읽어요.
- **빌려 온 빛, 내가 고른 빛.** 눈은 스스로 빛나지 않고 달빛을 받아 밝혀요. Snowlit도 자체 AI가 아니라 내가 고른
  AI의 빛으로 논문을 비춰요.
- **조용하고 가벼운 겨울밤.** 내 컴퓨터에서, 내 파일로, 조용히 돌아가는 가벼운 프로그램이에요.
- **정확함.** 눈빛 아래 글자 하나하나를 짚어 읽듯, 서지 정보는 출처에서 받은 그대로 정확하게 다뤄요.

## 로드맵과 기여

다음 계획(데스크톱 앱, 영어 화면, 다른 OS)은 [docs/ROADMAP.md](docs/ROADMAP.md), 빌드·테스트·릴리스 방법은
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)에 있어요. 이슈와 PR을 환영해요. 보내는 방법은
[CONTRIBUTING.md](CONTRIBUTING.md)(영어)에 있어요. 보안 문제는 공개 이슈 대신 비공개로 알려 주세요
([SECURITY.md](SECURITY.md)). 변경 내역은 [CHANGELOG.md](CHANGELOG.md)에 있어요.

## 라이선스

[GNU AGPL v3.0 이상](LICENSE) (`AGPL-3.0-or-later`)으로 배포해요. 고쳐서 배포하거나 서버로 서비스할 때도 소스를
같은 라이선스로 공개해야 해요.

## 감사의 말

공개 서지 데이터를 제공하는 [dblp](https://dblp.org), [Crossref](https://www.crossref.org),
[arXiv](https://arxiv.org), 그리고 [PDF.js](https://mozilla.github.io/pdf.js/),
[PyMuPDF](https://pymupdf.readthedocs.io), [KaTeX](https://katex.org), [FastAPI](https://fastapi.tiangolo.com).

<p align="right">(<a href="#readme-top">맨 위로</a>)</p>
