## ⭐ Featured: Azure Eye (LLM Test)

One of the notable blocks in Oasis — a challenge to render a gothic 3D spherical blue ASCII eye at 60 FPS with cursor tracking, blinking, saccades, and an `[OVERDRIVE]` mode.

Different models handled the task differently — results are saved as separate files:

| File | Source / Neural Network |
|---|---|
| [`azure_eyedeepseek.py`](./azure_eyedeepseek.py) | Base / reference implementation |
| [`azure_eyealisaai.py`](./azure_eyealisaai.py) | Alisa AI (Yandex) |
| [`azure_eyecloude.py`](./azure_eyecloude.py) | Claude (Anthropic) |
| [`azure_eyegemini.py`](./azure_eyegemini.py) | Gemini (Google) |
| [`azure_eyegigachat.py`](./azure_eyegigachat.py) | GigaChat (Sber) |
| [`azure_eyegpt.py`](./azure_eyegpt.py) | ChatGPT / GPT (OpenAI) |
| [`azure_eyegroq.py`](./azure_eyegroq.py) | Groq / Grok |
| [`azure_eyekimi.py`](./azure_eyekimi.py) | Kimi (Moonshot AI) |
| [`azure_eyeqwen.py`](./azure_eyeqwen.py) | Qwen (Alibaba) |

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
