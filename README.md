# Computer Control MCP

### MCP server that provides computer control capabilities, like mouse, keyboard, OCR, etc. using PyAutoGUI, RapidOCR, ONNXRuntime. Similar to 'computer-use' by Anthropic. With Zero External Dependencies.

<div align="center" style="text-align:center;font-family: monospace; display: flex; align-items: center; justify-content: center; width: 100%; gap: 10px">
    <a href="https://nextjs-boilerplate-ashy-nine-64.vercel.app/demo-computer-control"><img
            src="https://komarev.com/ghpvc/?username=AB498&label=DEMO&style=for-the-badge&color=CC0000" /></a>
    <a href="https://discord.gg/ZeeqSBpjU2"><img
            src="https://img.shields.io/discord/1095854826786668545?style=for-the-badge&color=0000CC" alt="Discord"></a>
    <a href="https://img.shields.io/badge/License-MIT-yellow.svg"><img
            src="https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge&color=00CC00" alt="License: MIT"></a>
    <a href="https://pypi.org/project/computer-control-mcp"><img
            src="https://img.shields.io/pypi/v/computer-control-mcp?style=for-the-badge" alt="PyPi"></a>
</div>

---

![MCP Computer Control Demo](https://github.com/AB498/computer-control-mcp/blob/main/demonstration.gif?raw=true)

## Quick Usage (MCP Setup Using `uvx`)

***Note:** Running `uvx computer-control-mcp@latest` for the first time will download python dependencies (around 70MB) which may take some time. Recommended to run this in a terminal before using it as MCP. Subsequent runs will be instant.* 

```json
{
  "mcpServers": {
    "computer-control-mcp": {
      "command": "uvx",
      "args": ["computer-control-mcp@latest"]
    }
  }
}
```

OR install globally with `pip`:
```bash
pip install computer-control-mcp
```
Then run the server with:
```bash
computer-control-mcp # instead of uvx computer-control-mcp, so you can use the latest version, also you can `uv cache clean` to clear the cache and `uvx` again to use latest version.
```

## Features

- Control mouse movements and clicks
- Type text at the current cursor position
- Take screenshots of the entire screen or specific windows with optional saving to downloads directory
- Extract text from screenshots using OCR (Optical Character Recognition)
- List and activate windows
- Press keyboard keys
- Drag and drop operations
- Enhanced screenshot capture for GPU-accelerated windows (Windows only)
- Click-through green activity border with a live action prompt while the AI operates the computer

## Note on GPU-accelerated Windows

Traditional screenshot methods like GDI/PrintWindow fail to capture GPU-accelerated windows, resulting in black screens. This impacts games, media players, Electron apps, browsers with GPU acceleration, streaming software, and CAD tools. Use WGC through `take_screenshot` tool's flag or `ENV` variable

## Configuration

### Custom Screenshot Directory

By default, screenshots are saved to the OS downloads directory. You can customize this by setting the `COMPUTER_CONTROL_MCP_SCREENSHOT_DIR` environment variable:

```json
{
  "mcpServers": {
    "computer-control-mcp": {
      "command": "uvx",
      "args": ["computer-control-mcp@latest"],
      "env": {
        "COMPUTER_CONTROL_MCP_SCREENSHOT_DIR": "C:\\Users\\YourName\\Pictures\\Screenshots"
      }
    }
  }
}
```

Or set it system-wide:
```bash
# Windows (PowerShell)
$env:COMPUTER_CONTROL_MCP_SCREENSHOT_DIR = "C:\Users\YourName\Pictures\Screenshots"

# macOS/Linux
export COMPUTER_CONTROL_MCP_SCREENSHOT_DIR="/home/yourname/Pictures/Screenshots"
```

If the specified directory doesn't exist, the server will fall back to the default downloads directory.

### Activity Overlay

On Windows, every mouse, keyboard, window-activation, screenshot, OCR, and batch action displays a click-through green screen border and a status card such as `AI is controlling this computer` / `Click screen`. The overlay does not take focus or intercept mouse input, and it is temporarily hidden while screenshots are captured so it does not affect screenshot or OCR results.

On first use, the overlay reads the operating-system locale with Python's `locale` module and localizes its prompts. English, Simplified Chinese, Japanese, Russian, Korean, Spanish, French, and German are supported. If detection fails or the language is not preset, the overlay falls back to English.

The overlay is enabled by default. Disable it with:

```json
{
  "mcpServers": {
    "computer-control-mcp": {
      "command": "computer-control-mcp",
      "env": {
        "COMPUTER_CONTROL_MCP_OVERLAY": "0"
      }
    }
  }
}
```

You can customize the main title with `COMPUTER_CONTROL_MCP_OVERLAY_TEXT`.

### Automatic WGC for Specific Windows

You can configure the system to automatically use Windows Graphics Capture (WGC) for specific windows by setting the `COMPUTER_CONTROL_MCP_WGC_PATTERNS` environment variable. This variable should contain comma-separated patterns that match window titles:

```json
{
  "mcpServers": {
    "computer-control-mcp": {
      "command": "uvx",
      "args": ["computer-control-mcp@latest"],
      "env": {
        "COMPUTER_CONTROL_MCP_WGC_PATTERNS": "obs, discord, game, steam"
      }
    }
  }
}
```

Or set it system-wide:
```bash
# Windows (PowerShell)
$env:COMPUTER_CONTROL_MCP_WGC_PATTERNS = "obs, discord, game, steam"

# macOS/Linux
export COMPUTER_CONTROL_MCP_WGC_PATTERNS="obs, discord, game, steam"
```

When this variable is set, any window whose title contains any of the specified patterns will automatically use WGC for screenshot capture, eliminating black screens for GPU-accelerated applications.

## Available Tools

### Batch & Sequence Execution
- `execute_actions(actions: List[Dict[str, Any]], fail_fast: bool = True, failsafe: Optional[bool] = None)`: Execute a batch/sequence of operations in a single tool call without LLM round-trip delays. Ideal for smooth mouse movement / curves, multi-step macros, and complex workflows.

Supported actions:
- `move` / `move_mouse`: `{"type": "move", "x": 500, "y": 300, "duration": 0.0}`
- `move_rel`: `{"type": "move_rel", "x_offset": 50, "y_offset": -20}`
- `curve` / `move_curve`: `{"type": "curve", "points": [[x1, y1], [x2, y2], ...], "interval_ms": 5}`
- `click` / `click_screen`: `{"type": "click", "x": 500, "y": 300, "button": "left", "clicks": 1}`
- `double_click`: `{"type": "double_click", "x": 500, "y": 300}`
- `right_click`: `{"type": "right_click", "x": 500, "y": 300}`
- `mouse_down` / `mouse_up`: `{"type": "mouse_down", "button": "left"}`
- `drag` / `drag_mouse`: `{"type": "drag", "from_x": 100, "from_y": 100, "to_x": 400, "to_y": 400}`
- `scroll`: `{"type": "scroll", "clicks": -5}`
- `type` / `type_text`: `{"type": "type", "text": "Hello world"}`
- `press` / `press_keys`: `{"type": "press", "keys": "enter"}` or `{"type": "press", "keys": ["ctrl", "c"]}`
- `hotkey`: `{"type": "hotkey", "keys": ["ctrl", "shift", "p"]}`
- `key_down` / `key_up`: `{"type": "key_down", "key": "shift"}`
- `wait` / `sleep`: `{"type": "wait", "milliseconds": 250}` or `{"type": "wait", "seconds": 0.5}`
- `activate_window`: `{"type": "activate_window", "title_pattern": "Chrome"}`

### Mouse Control
- `click_screen(x: int, y: int)`: Click at specified screen coordinates
- `move_mouse(x: int, y: int)`: Move mouse cursor to specified coordinates
- `drag_mouse(from_x: int, from_y: int, to_x: int, to_y: int, duration: float = 0.5)`: Drag mouse from one position to another
- `mouse_down(button: str = "left")`: Hold down a mouse button ('left', 'right', 'middle')
- `mouse_up(button: str = "left")`: Release a mouse button ('left', 'right', 'middle')

### Keyboard Control
- `type_text(text: str)`: Type the specified text at current cursor position
- `key_down(key: str)`: Hold down a specific keyboard key until released
- `key_up(key: str)`: Release a specific keyboard key
- `press_keys(keys: Union[str, List[Union[str, List[str]]]])`: Press keyboard keys (supports single keys, sequences, and combinations)

### Screen and Window Management
- `take_screenshot(title_pattern: str = None, use_regex: bool = False, threshold: int = 10, scale_percent_for_ocr: int = None, save_to_downloads: bool = False, use_wgc: bool = False)`: Capture screen or window
- `take_screenshot_with_ocr(title_pattern: str = None, use_regex: bool = False, threshold: int = 10, scale_percent_for_ocr: int = None, save_to_downloads: bool = False)`: Extract adn return text with coordinates using OCR from screen or window
- `get_screen_size()`: Get current screen resolution
- `list_windows()`: List all open windows
- `activate_window(title_pattern: str, use_regex: bool = False, threshold: int = 60)`: Bring specified window to foreground
- `wait_milliseconds(milliseconds: int)`: Wait for a specified number of milliseconds

### Testing MCP Server with `mcp-caller`

You can quickly test the MCP server tools without an MCP client using [mcp-caller](https://www.npmjs.com/package/mcp-caller):

```bash
# List all available tools
npx mcp-caller --server-json '{"type":"stdio","command":"uvx","args":["computer-control-mcp@latest","server"]}' --list-tools

# Call a specific tool
npx mcp-caller --server-json '{"type":"stdio","command":"uvx","args":["computer-control-mcp@latest","server"]}' --tool list_windows --params-json '{}'
```

## Development

### Setting up the Development Environment

```bash
# Clone the repository
git clone https://github.com/AB498/computer-control-mcp.git
cd computer-control-mcp

# Build/Run:

# 1. Install in development mode | Meaning that your edits to source code will be reflected in the installed package.
pip install -e .

# Then Start server | This is equivalent to `uvx computer-control-mcp@latest` just the local code is used
computer-control-mcp

# -- OR --

# 2. Build after `pip install hatch` | This needs version increment in orer to reflect code changes
hatch build

# Windows
$latest = Get-ChildItem .\dist\*.whl | Sort-Object LastWriteTime -Descending | Select-Object -First 1
pip install $latest.FullName --upgrade 

# Non-windows
pip install dist/*.whl --upgrade

# Run
computer-control-mcp
```

### Running Tests

```bash
python -m pytest
```

## API Reference

See the [API Reference](docs/api.md) for detailed information about the available functions and classes.

## License

MIT

## For more information or help

- [Email (abcd49800@gmail.com)](mailto:abcd49800@gmail.com)
- [Discord (CodePlayground)](https://discord.gg/ZeeqSBpjU2)
