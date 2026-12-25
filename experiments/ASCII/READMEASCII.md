## ⭐ Featured: Azure Eye (LLM Test)

One of the notable blocks in Oasis — a challenge to render a gothic 3D spherical blue ASCII eye at 60 FPS with cursor tracking, blinking, saccades, and an `[OVERDRIVE]` mode.

Different models handled the task differently — results are saved as separate files:

## 🖼 Previews & Implementations

| File | Preview | Description | Run |
|---|---|---|---|
| [`azure_eye.py`](../../azure_eye.py) | [![azure_eye](../../previews/azure_eye.png)](../../previews/azure_eye.png) | Base / reference implementation | `python azure_eye.py` |
| [`azure_eyealisaai.py`](./azure_eyealisaai.py) | [![alisa](../../previews/azure_eyealisaai.png)](../../previews/azure_eyealisaai.png) | Alisa AI (Yandex) version | `python azure_eyealisaai.py` |
| [`azure_eyecloude.py`](./azure_eyecloude.py) | [![claude](../../previews/azure_eyecloude.png)](../../previews/azure_eyecloude.png) | Claude (Anthropic) version | `python azure_eyecloude.py` |
| [`azure_eyedeepseek.py`](./azure_eyedeepseek.py) | [![deepseek](../../previews/azure_eyedeepseek.png)](../../previews/azure_eyedeepseek.png) | DeepSeek version | `python azure_eyedeepseek.py` |
| [`azure_eyegemini.py`](./azure_eyegemini.py) | [![gemini](../../previews/azure_eyegemini.png)](../../previews/azure_eyegemini.png) | Gemini (Google) version | `python azure_eyegemini.py` |
| [`azure_eyegigachat.py`](./azure_eyegigachat.py) | [![gigachat](../../previews/azure_eyegigachat.png)](../../previews/azure_eyegigachat.png) | GigaChat (Sber) version | `python azure_eyegigachat.py` |
| [`azure_eyegpt.py`](./azure_eyegpt.py) | [![gpt](../../previews/azure_eyegpt.png)](../../previews/azure_eyegpt.png) | ChatGPT / GPT (OpenAI) version | `python azure_eyegpt.py` |
| [`azure_eyegroq.py`](./azure_eyegroq.py) | [![grok](../../previews/azure_eyegroq.png)](../../previews/azure_eyegroq.png) | Groq / Grok (xAI) version | `python azure_eyegroq.py` |
| [`azure_eyekimi.py`](./azure_eyekimi.py) | [![kimi](../../previews/azure_eyekimi.png)](../../previews/azure_eyekimi.png) | Kimi (Moonshot AI) version | `python azure_eyekimi.py` |
| [`azure_eyeqwen.py`](./azure_eyeqwen.py) | [![qwen](../../previews/azure_eyeqwen.png)](../../previews/azure_eyeqwen.png) | Qwen (Alibaba) version | `python azure_eyeqwen.py` |

### Controls (Azure Eye)
- **Mouse** — smooth gaze tracking; near the center triggers `[OVERDRIVE]` and pupil dilation.
- **Cursor outside window** — random micro-saccades.
- **Space** — manual blink (auto-blink every 3–6 sec).
- **G** — glitch shift and chromatic aberration.
- **O** — force `[OVERDRIVE]`.
- **1 / 2 / 3** — scale presets.
- **Esc** — exit.

---

## ⚙️ Requirements & Running

Most scripts are written for **Python 3.12+** (tested on 3.14).

Base dependencies for visual projects:

```bash
pip install numpy
