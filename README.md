# 🌴 Oasis

**Oasis** is an open-source workshop, archive, and sandbox for code, graphics, utilities, and experiments. It contains both my own hand-written projects and test cases generated/assisted by various LLMs (GPT, Claude, Gemini, Qwen, Kimi, GigaChat, Grok, Alisa AI, etc.).

The repository is continuously updated with personal scripts, automation tools, procedural graphics, ASCII animations, UI prototypes, and comparisons of LLM capabilities on complex tasks.

---

## 📂 Repository Structure

As the project grows, content is grouped by topic (folders/prefixes):

- **Personal projects & utilities** — custom scripts, tools, and solutions for specific tasks.
- **`azure_eye*`** — a collection of 3D spherical gothic ASCII eye implementations (LLM test & comparison).
- **`graphics/` / visual** — procedural graphics, animations, rendering.
- **`experiments/`** — LLM tests, benchmarks, unconventional ideas, and prototypes.
- **`games/` / interactive** — mini-games and interactive scenes.

*(Structure will expand as new files and folders are added.)*

---

## ⭐ Featured: Azure Eye (LLM Test)

One of the notable blocks in Oasis — a challenge to render a gothic 3D spherical blue ASCII eye at 60 FPS with cursor tracking, blinking, saccades, and an `[OVERDRIVE]` mode.

Different models handled the task differently — results are saved as separate files:

| File | Source / Neural Network |
|---|---|
| [`azure_eye.py`](./azure_eye.py) | Base / reference implementation |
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
