# Claude Image — inline-images

本项目基于 [chrisns/claude-image-cli-mod](https://github.com/chrisns/claude-image-cli-mod)（MIT），保留上游许可证及功能，新增原生会话图片预览命令、Read 图片结果支持及 iTerm2 Overlay 局部重绘修复。

## 中文快速开始（推荐：iTerm2 + 原生 Image）

实测环境：macOS、iTerm2 3.7.9、Claude Code 2.1.332。无需替换 `claude` 命令。

```bash
python3 -m venv ~/.claude/inline-images-venv
~/.claude/inline-images-venv/bin/python -m pip install Pillow
claude plugin install inline-images --marketplace vect0-0/claude-image --scope user \
  --config renderer=image \
  --config python="$HOME/.claude/inline-images-venv/bin/python" \
  --config mermaid=false --config models=false
```

在 iTerm2 中启动 `claude`，执行 `/tui fullscreen`，再执行 `/tui` 确认当前为 fullscreen。若插件尚未加载，请重新启动 Claude Code。

在会话中执行 `/image-preview /absolute/path/to/image.jpg`，支持 PNG/JPG。也可让 Claude 使用 Read 读取图片（新增预览逻辑尚未完成真实终端专项验收）。原有 imgcat 和 SendUserFile 等能力保留，但不同工具输出路径的实际显示效果可能不同。

**验收状态：** 用户已确认原生 Image 模式高清大图完整显示；快速滚动时可能暂时缺失部分像素，停止滚动后恢复。用户已接受此行为。用户上传图片自动预览、Agent 自动预览的全部场景尚未验收。经典界面下的 Overlay 模式仍可能存在局部像素缺失，不作为推荐方案。

原生 Image 模式不需要 iTerm2 Python API。若选择旧 Overlay 模式，则另外安装 `iterm2` Python 包并开启 iTerm2 Settings → General → Magic → Enable Python API。可通过插件配置切换 renderer；变更后重启 Claude Code。使用 `/plugin uninstall inline-images` 卸载。

### 开发与测试

```bash
claude plugin test mod
~/.claude/inline-images-venv/bin/python -m pip install iterm2
~/.claude/inline-images-venv/bin/python -m unittest discover -s mod/tests
```

最近回归：插件 126 项通过，Python 114 项通过、26 项跳过，零失败。自动化测试不替代真实终端视觉验收。以下保留上游英文文档（其中 iTerm2 Overlay 安装说明属于旧方案）。

---

**See the pictures in your Claude Code transcript.**

[![test](https://github.com/chrisns/claude-image-cli-mod/actions/workflows/test.yml/badge.svg)](https://github.com/chrisns/claude-image-cli-mod/actions/workflows/test.yml)
[![MIT licence](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)

inline-images is a mod for [Claude Code](https://claude.com/claude-code). Many command-line tools print images with the [iTerm2 inline images protocol](https://iterm2.com/documentation-images.html): `imgcat`, `it2cat`, `chafa -f iterm`, `timg -p iterm`, `wezterm imgcat`, matplotlib backends and more. Claude Code does not show these images. You see "Ran 1 shell command", and the model reads a wall of base64.

This mod shows each image under the tool call that printed it. It also shows the images that Claude sends to you. It draws the Mermaid diagrams that Claude writes, Wardley maps included. And it draws 3D models (STL, OBJ, 3MF and PLY) from four sides.

| Without the mod | With the mod |
|---|---|
| ![Claude Code shows only "Ran 1 shell command"](docs/screenshots/without-mod.png) | ![Claude Code shows the photo of the Earth under the Bash call](docs/screenshots/with-mod.png) |

The picture on the right is a real iTerm2 image, at full resolution, inside a running Claude Code session.

![A command prints two images: each row shows a block preview first, then the real image](docs/screenshots/gallery.gif)

In iTerm2 each picture comes in as a block preview, then the real image replaces it.

## Contents

- [Quick start](#quick-start)
- [Features](#features)
- [Terminals](#terminals)
- [Options](#options)
- [How it works](#how-it-works)
- [Troubleshooting](#troubleshooting)
- [FAQ](#faq)
- [Security](#security)
- [Uninstall](#uninstall)
- [Develop](#develop)

## Quick start

1. Install the mod. Type this in a Claude Code session:

   ```
   /plugin install inline-images --marketplace chrisns/claude-image-cli-mod
   ```

   Answer `y` to add the marketplace. Then choose a scope.

2. Install Pillow, the image library that the mod uses:

   ```
   python3 -m pip install Pillow
   ```

3. For real pixels in iTerm2, do two more steps:

   - Run `python3 -m pip install iterm2`.
   - In iTerm2, open **Settings > General > Magic** and select **Enable Python API**.

4. Test it. Ask Claude:

   > Download https://raw.githubusercontent.com/chrisns/claude-image-cli-mod/main/docs/fixtures/earth.jpg and show it with imgcat.

   If you do not have `imgcat`, this command prints the same sequence:

   ```
   printf '\033]1337;File=inline=1:%s\a\n' "$(base64 < earth.jpg | tr -d '\n')"
   ```

   You see the Earth under the Bash call, with a caption such as `earth.jpg · 800×800 · JPEG · 141.6 KB`.

## Features

- **Previews in the transcript.** Each image appears under the tool call that printed it, with its name, size and format.
- **Real pixels.** iTerm2, WezTerm, kitty and Ghostty show the real image. Other terminals show a preview in coloured blocks.
- **Images that Claude sends.** An image file that Claude delivers with `SendUserFile` or `SendUserMessage` appears under the delivery. [See it](#images-that-claude-sends).
- **3D models.** Claude can show you an STL, OBJ, 3MF or PLY file from four sides, and it sees the same picture, so it can check the model it made. [See it](#3d-models).
- **Diagrams.** Claude can draw Mermaid diagrams: flowcharts, sequence diagrams, ER diagrams, Gantt charts, mind maps, Wardley maps and more. Each one appears as a picture in Claude's reply. [See them](#diagrams).
- **Click to open.** Click a picture to open it in your system's viewer, for example Preview on macOS.
- **A clean context.** The model reads `[inline image: earth.jpg, 141.6 KB, data left out; the user sees a preview if their terminal can draw it]`, not 190,000 characters of base64.
- **Large images.** Claude Code cuts tool output at 30,000 characters. The mod reads the whole output from the file where Claude Code saves it.
- **The right shape.** The mod measures your terminal's cell size and keeps the picture's aspect ratio.
- **The whole protocol.** `File=`, chunked `MultipartFile`, the tmux passthrough wrapper, the `BEL` and `ST` terminators, `width`, `height` and `preserveAspectRatio`. A download (`inline=0`) is not shown, and its note says so.
- **Animations.** An animated GIF, WebP or PNG plays: natively in iTerm2 and WezTerm, frame by frame in kitty, Ghostty and the block preview. [See how](#animations).
- **Transparency** and several images in one command.

### Diagrams

Ask Claude for a diagram, and it draws one. The mod tells Claude that it can, and how to write a Wardley map:

![Claude draws a Wardley map of an online bookshop, and the map appears in the reply](docs/screenshots/mermaid-wardley.gif)

Every Mermaid diagram type works. These four came from four one-line requests:

![A sequence diagram, an ER diagram, a mind map and a Gantt chart, each drawn in a Claude reply](docs/screenshots/mermaid-gallery.png)

- Each complete ```` ```mermaid ```` block in a reply becomes a picture in its place. The text around it stays text.
- A new diagram shows a short "drawing a … diagram" line for a second or two, then the picture.
- A diagram with an error shows its source and the reason.
- Click a diagram to open it full size.
- One reply draws up to 16 diagrams. A diagram after the 16th stays as its source text.

Diagrams need [mermaid-cli](https://github.com/mermaid-js/mermaid-cli) and a Chrome-family browser (Chrome, Chromium, Edge or Brave):

```
npm install -g @mermaid-js/mermaid-cli
```

Without `mmdc`, Claude is not told about diagrams, and ```` ```mermaid ```` blocks stay as text.

### Images that Claude sends

Ask Claude to send you an image, and it shows under the delivery:

![Claude delivers earth.jpg with SendUserFile, and the photo appears under the delivery](docs/screenshots/deliver.gif)

### Animations

An animated GIF, WebP or PNG plays in the transcript, as it does in a browser:

- In iTerm2 and WezTerm, the overlay draws the animation as one GIF, and the terminal plays it. Claude Code is not involved, so it costs nothing while it plays.
- In kitty and Ghostty, the mod swaps each frame into the picture, at the frame's own speed.
- In other terminals, the block preview plays frame by frame.
- It keeps the picture's own timing and number of loops. A frame shorter than 20 ms shows for 100 ms, as browsers do.
- In kitty, Ghostty and the block preview, an animation stops after 10 minutes, so an old GIF far back in a session does not keep repainting. Draw the row again (scroll to it, or resize) to start it again.
- An animation of more than 300 frames, or one too large for its box, shows its first frame.

### 3D models

Ask Claude to show you a model, or let it check one it has just made. The mod gives Claude a `show_model` tool, and the model appears under the call as one picture of four views:

![A bracket drawn from the front, the right, the top and from an isometric angle, with its size and triangle count](docs/screenshots/model-views.png)

- The front, right and top views have the same scale, so the part keeps its size from view to view. The fourth view is isometric, from the front right and above.
- Faces further back are darker, and creases and outlines are drawn as lines, so steps and bosses show in the flat views.
- Z is up, as in slicers, CAD and OpenSCAD. For a Y-up model (most OBJ exports, scans and sculpts), Claude passes `up: "y"`.
- Claude gets the picture too, so it can see a wrong hole or a missing wall before you print.
- A model file that Claude sends you with `SendUserFile` is drawn the same way.
- The mod caches each picture. When the file changes, it draws the picture again.
- A large mesh takes longer: about 3 seconds for 140,000 triangles, and 10 to 20 seconds for a scan of 2 million or a 3MF of several plates. The mod thins a mesh of more than 200,000 triangles first.

3D models need Pillow and nothing else: the mod reads the files and draws the views itself.

## Terminals

| Terminal | What you see | How |
|---|---|---|
| iTerm2 | Real pixels | The [iTerm2 overlay](#real-pixels-in-iterm2). It needs the `iterm2` Python module and the Python API. |
| iTerm2 without the Python API | Coloured blocks | The `cells` renderer. |
| WezTerm | Real pixels | The [WezTerm overlay](#real-pixels-in-wezterm). It needs one line in your WezTerm config. |
| WezTerm without that line | Coloured blocks | The `cells` renderer. |
| kitty, Ghostty | Real pixels | Claude Code's own `Image` element, which uses the kitty graphics protocol. |
| Any other terminal | Coloured blocks | The `cells` renderer. Each cell holds 2 by 2 blocks of colour. |

The same photo in kitty and in Ghostty:

| kitty | Ghostty |
|---|---|
| ![The photo of the Earth in kitty, drawn with real pixels](docs/screenshots/with-mod-kitty.png) | ![The photo of the Earth in Ghostty, drawn with real pixels](docs/screenshots/with-mod-ghostty.png) |

This is the block preview that other terminals show:

![The photo of the Earth drawn with coloured block characters](docs/screenshots/with-mod-cells.png)

## Options

Change the options in the config menu of Claude Code, or under `pluginConfigs` in your settings.

| Option | Default | What it does |
|---|---|---|
| `renderer` | `auto` | `auto` uses `iterm` in iTerm2, `wezterm` in WezTerm, `image` in kitty and Ghostty, and `cells` in other terminals. You can also set `iterm`, `wezterm`, `image` or `cells`. |
| `max_columns` | `100` | The widest that a preview can be, from 1 to 255 columns. A preview is never wider than the transcript. |
| `max_rows` | `28` | The tallest that a preview can be, from 1 to 255 rows. |
| `palette` | `0` | Reduce a block preview to this many colours, from 0 to 256. `0` keeps all colours. A value near `32` can look cleaner on a busy picture. |
| `mermaid` | `true` | Draw ```` ```mermaid ```` blocks in replies as pictures, and tell Claude that it can draw diagrams. |
| `mermaid_theme` | `default` | The Mermaid theme: `default`, `neutral`, `dark` or `forest`. Diagrams are drawn on white. |
| `diagram_max_rows` | `40` | The tallest that a diagram can be, from 1 to 255 rows. Diagrams carry small text, so they may be taller than images. |
| `models` | `true` | Give Claude the `show_model` tool, and draw model files that Claude sends. |
| `hide_from_model` | `true` | Replace the image data in the tool result with a short note. |
| `python` | `python3` | The Python 3 that runs the helper and the iTerm2 overlay. |

## How it works

1. A `ui.render` hook looks for `ESC ] 1337 ; File=` in the output of each tool call.
2. [`mod/hooks/osc1337.ts`](mod/hooks/osc1337.ts) reads the sequences.
3. [`mod/bin/render.py`](mod/bin/render.py) decodes the image and scales it to fit a box of cells. It reads the cell size from the terminal with `TIOCGWINSZ`.
4. The mod draws the box with the renderer that your terminal supports.
5. A transparent click layer ([`mod/hooks/click.tsx`](mod/hooks/click.tsx)) lies over each picture. A click opens the picture.
6. A `prompt.compose` hook adds a short guide to Claude's system prompt: a ```` ```mermaid ```` block becomes a picture, and this is the Wardley map syntax. `render.py mermaid` draws each block with `mmdc` and caches the picture by its source.
7. When Claude calls `show_model`, `render.py model` draws the four views with [`mod/bin/model3d.py`](mod/bin/model3d.py). The tool returns the picture to Claude, and the row draws it like any other image.
8. A `session.append` hook removes the image data from what the model reads. The transcript keeps the whole output, so the preview comes back when you resume a session.

### Real pixels in iTerm2

Claude Code owns the screen, so a mod cannot print an escape sequence. Claude Code's `Image` element uses kitty Unicode placeholders, and iTerm2 does not draw those. So the `iterm` renderer works beside Claude Code:

1. The mod draws the block preview. The first 5 cells of each row hold a hidden marker: braille glyphs in the colour of the cell. The marker carries the box's id and the row number.
2. [`mod/bin/iterm_overlay.py`](mod/bin/iterm_overlay.py) starts with the session. It watches the screen through the iTerm2 Python API.
3. When it finds a box, it writes the real image over it with the iTerm2 protocol. It saves the cursor before and restores it after.

<details>
<summary>How the overlay keeps the screen correct</summary>

Claude Code repaints only the cells that it thinks have changed. An image that is in the wrong place stays there. These rules prevent that:

- Each marker glyph includes the row number. When a box moves, every marker cell changes. Claude Code repaints them, and the overlay finds the box in its new place.
- A box must stay in one place for one look. The overlay reads the screen again just before it draws.
- The overlay draws only rows that show the box and nothing else. So an image never hides a hint or a menu that Claude Code draws over the transcript.
- If Claude Code repaints part of an image in place, the overlay draws the image again.
- A box that the edge of the screen cuts gets a cropped image.
- A large image goes as a chunked `MultipartFile` in one write. iTerm2 prints a single `File=` sequence of about 1 MB as text.

</details>

### Real pixels in WezTerm

WezTerm does not draw kitty Unicode placeholders either, so the mod uses the same overlay idea as in iTerm2:

1. Copy [`mod/wezterm/inline_images.lua`](mod/wezterm/inline_images.lua) next to your `wezterm.lua`, and add this line before `return config`:

   ```lua
   require('inline_images').apply(config)
   ```

2. [`mod/bin/wezterm_overlay.py`](mod/bin/wezterm_overlay.py) starts with the session. The Lua file writes the pane's screen text to a file for it (`pane:get_lines_as_text`), and the overlay finds the boxes there by their markers. It does not use `wezterm cli get-text`: that call sends every image in the pane with the text, and polling it stalls WezTerm.
3. It puts each image, as one escape sequence, in `~/.local/state/inline-images/wezterm` (a folder only you can open). The Lua file hands it to `pane:inject_output`.

<details>
<summary>Why not write to the pane's tty?</summary>

- Bytes that another process writes to the tty mix with Claude Code's own output. A large image then breaks in the middle, and its base64 shows as text. `inject_output` runs inside WezTerm, between whole actions of Claude Code's output.
- `inject_output` does not repaint the window, so the Lua file changes the window's right status to one or two spaces after each image, and WezTerm repaints. A right status of your own is overwritten until your next `update-status`.
- The Lua file works on WezTerm's `update-status` event, so images show within one `status_update_interval`. It sets 250 ms unless your config sets a value first. Timers do not work here: WezTerm loads the config again often, and a timer started then fires late or never.
- WezTerm draws only a single `File=` sequence; it ignores `MultipartFile`.
- The screen text cannot tell an image cell from a text cell: WezTerm draws an image over the text in its cells. So the overlay erases the cells before it draws the image. A blank cell where it drew is an image cell; a glyph there means Claude Code painted the cell again.

</details>

## Troubleshooting

**No preview, and the raw output shows.** The mod is not loaded. Run `/plugin` and check that `inline-images` is enabled.

**A dim line says `no preview: …`.** The helper could not draw the image. The text after `no preview:` gives the reason:

- `no image decoder`: install Pillow, or set the `python` option to a Python that has it.
- `not a supported image format`: the mod draws only PNG, JPEG, GIF, WebP, BMP, TIFF and ICO.
- `the image is too large`: the image has more than 40 million pixels, which is too many to decode safely.

**A diagram stays as text, or says `not drawn`.** Check that `mmdc --version` works in the shell that starts Claude Code. The text after `not drawn:` is Mermaid's own error message. To have Claude fix the diagram, paste that message back to it. The mod tries each diagram one time in a session. A changed diagram is a new diagram, so the mod tries it again. If you fix the cause outside the diagram, for example you install `mmdc`, start a new session.

**iTerm2 shows blocks, not real pixels.**

1. Check that `python3 -c "import iterm2"` works in the Python that the `python` option names.
2. Check that iTerm2 > Settings > General > Magic > **Enable Python API** is on.
3. Start a new Claude Code session.

To see why the overlay is off, set the `renderer` option to `iterm`. A message then tells you the reason.

If real pixels worked before, the mod tells you when they stop, even in `auto` mode. A common cause is an upgrade of Python: for example, Homebrew moves `python3` to a new version, and the `iterm2` module stays with the old one. The message names the Python that needs the module. You do not have to restart iTerm2. Install the module, then start a new Claude Code session.

**The picture tears while you scroll.** In iTerm2, the overlay draws again when the screen stops moving. A picture can look broken for a moment during a fast scroll.

**Over ssh.** Real pixels need the mod and the terminal on the same machine. Over ssh you see the block preview.

## FAQ

**Can Claude see the images?** No. The model reads a short note. To let Claude look at a picture, ask it to read the image file.

**Why not sixel?** Claude Code draws its screen itself. A mod can give it only text, cells and kitty images. The iTerm2 overlay is the one way to draw pixels beside it.

**Where does the mod keep the images?** In your user cache folder: `~/Library/Caches/inline-images` on macOS, or `~/.cache/inline-images` on Linux. Only your user can read the folder. The mod deletes files that are older than 24 hours.

**Does it send anything over the network?** No. Diagrams are drawn by `mmdc` in a local browser.

**Can I turn the diagrams off?** Yes. Set the `mermaid` option to `false`.

**Is it safe to show an image from an unknown source?** The mod treats all tool output as untrusted. See [Security](#security).

**Why braille glyphs in the iTerm2 marker?** No prompt, reply or diff uses them, and each glyph is one cell wide.

## Security

Any program, file or web page can control the output that the mod reads. So:

- It decodes only PNG, JPEG, GIF, WebP, BMP, TIFF and ICO. It checks the first bytes of the data before any decoder runs. PostScript, PDF and SVG never reach Ghostscript or ImageMagick.
- It refuses an image of more than 40 million pixels before it decodes it.
- It keeps its cache in a folder that only your user can read, and it writes each file atomically.
- A click opens the cached copy of an image, with the extension of the format that was decoded. It never opens a path that the tool output names. Before it opens a file, the helper checks that the file is an image in the cache, and not a link to another place.
- It removes control and format characters from file names before it shows them.
- It scans untrusted text in linear time.
- The iTerm2 overlay writes only base64 image data and cursor moves to the terminal.
- `show_model` reads only `.stl`, `.obj`, `.3mf` and `.ply` files, with Python's own parsers: no converter or other program runs. Claude gets back only a picture of the model, not the file. It refuses a file of more than 512 MB, a 3MF that unpacks to more than 1 GB, and a model of more than 5 million triangles.

To report a problem, read [SECURITY.md](SECURITY.md).

## Uninstall

```
/plugin uninstall inline-images
```

To remove the marketplace too, run `/plugin marketplace remove claude-image-cli-mod`. To remove the cache, delete `~/Library/Caches/inline-images` on macOS, or `~/.cache/inline-images` on Linux.

## Develop

Run the mod from a clone:

```
claude --plugin-dir ./mod
```

Run the checks:

```
claude plugin validate .
claude plugin test mod
python3 -m unittest discover -s mod/tests -p 'test_*.py'
```

The [CI workflow](.github/workflows/test.yml) runs the same checks on Linux and macOS, with Pillow and with ImageMagick.

To type-check, start one session with the mod, so that Claude Code writes the types into `mod/.claude-plugin/types`. Then run `npx -p typescript tsc -p mod`.

To see each draw of the iTerm2 overlay, start `claude` with `INLINE_IMAGES_DEBUG=/tmp/overlay.log`.

### Screenshots and GIFs

The scripts in [`scripts/`](scripts) drive iTerm2, Ghostty and kitty on macOS. They start a session with Haiku, send a prompt and save the window. Your terminal needs the Screen Recording permission.

```
scripts/screenshot.sh docs/screenshots/raw-with.png with 'Use the Bash tool to run ~/.iterm2/imgcat docs/fixtures/earth.jpg. Do not read the file yourself. Reply with the single word: done.'
python3 scripts/crop-screenshot.py docs/screenshots/raw-with.png docs/screenshots/with-mod.png
scripts/record.sh docs/screenshots/deliver.gif 'Send me the file docs/fixtures/earth.jpg with the SendUserFile tool. Do not read it. Then reply in one short sentence.'
scripts/screenshot-app.sh kitty docs/screenshots/raw-kitty.png 'Use the Bash tool to run ~/.iterm2/imgcat -H 16 docs/fixtures/earth.jpg. Reply with the single word: done.'
```

`crop-screenshot.py` and `make-gif.py` remove the input box, the status lines, the line above the input box and the start-up banner. `record.sh` needs ffmpeg.

## Credits

- `docs/fixtures/earth.jpg` is [The Earth seen from Apollo 17](https://commons.wikimedia.org/wiki/File:The_Earth_seen_from_Apollo_17.jpg), a NASA photo in the public domain.
- `docs/fixtures/earth-cutout.png` is the same photo with a transparent background.
- `docs/fixtures/gradient.png` was made for this project. It is under the MIT licence.

## Licence

MIT. See [LICENSE](LICENSE).
