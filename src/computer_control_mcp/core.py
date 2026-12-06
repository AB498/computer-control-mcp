#!/usr/bin/env python3
"""
Computer Control MCP - Core Implementation
A compact ModelContextProtocol server that provides computer control capabilities
using PyAutoGUI for mouse/keyboard control.
"""

import json
import shutil
import sys
import os
from typing import Dict, Any, List, Optional, Tuple
from io import BytesIO
import re
import asyncio
import uuid
import datetime
from pathlib import Path
import tempfile
from typing import Union
import threading

from .screen_overlay import (
    ai_activity,
    begin_ai_activity,
    prepare_for_screenshot,
    shutdown_overlay,
    tr,
)

# --- Auto-install dependencies if needed ---
import pyautogui
from mcp.server.fastmcp import FastMCP, Image
import mss
from PIL import Image as PILImage

try:
    import pywinctl as gw
except (NotImplementedError, ImportError):
    import pygetwindow as gw
from fuzzywuzzy import fuzz, process

import cv2
from rapidocr import RapidOCR

from pydantic import BaseModel

BaseModel.model_config = {"arbitrary_types_allowed": True}

engine = RapidOCR()


DEBUG = True  # Set to False in production
RELOAD_ENABLED = True  # Set to False to disable auto-reload

# Create FastMCP server instance at module level
mcp = FastMCP("ComputerControlMCP")


# Try to import Windows Graphics Capture API
try:
    from windows_capture import WindowsCapture, Frame, InternalCaptureControl
    WGC_AVAILABLE = True
except ImportError:
    WGC_AVAILABLE = False


# Determine mode automatically
IS_DEVELOPMENT = os.getenv("ENV") == "development"

def ensure_interactive_desktop() -> None:
    """Ensure the current thread is attached to the interactive desktop ('Default') on Windows."""
    if sys.platform == "win32":
        try:
            import ctypes
            user32 = ctypes.windll.user32
            h_desk = user32.OpenDesktopW("Default", 0, False, 0x01FF)
            if h_desk:
                user32.SetThreadDesktop(h_desk)
        except Exception as e:
            log(f"Warning: could not switch to Default desktop: {e}")



def log(message: str) -> None:
    """Write a diagnostic message to stderr.

    stderr, never stdout: this server speaks the MCP JSON-RPC protocol over
    stdout, so any non-protocol text written there corrupts the message stream
    and breaks the client. This applies in production too, not just in
    development, so the output destination must not depend on IS_DEVELOPMENT.

    Handles Unicode encoding errors gracefully to prevent crashes
    when printing special characters on Windows terminals.
    """
    prefix = "[DEV]" if IS_DEVELOPMENT else "[PROD]"
    try:
        print(f"{prefix} {message}", file=sys.stderr)
    except UnicodeEncodeError:
        # Handle encoding errors by escaping or replacing problematic characters
        safe_message = message.encode('utf-8', errors='replace').decode('utf-8')
        try:
            print(f"{prefix} {safe_message}", file=sys.stderr)
        except Exception:
            pass
    except Exception:
        # Fallback for any other printing errors
        try:
            print(f"{prefix} {repr(message)}", file=sys.stderr)
        except Exception:
            # Last resort - if even repr fails, don't crash
            pass


def get_downloads_dir() -> Path:
    """Get the directory for saving screenshots.

    Checks for COMPUTER_CONTROL_MCP_SCREENSHOT_DIR environment variable first,
    then falls back to the OS downloads directory.
    """
    # Check for custom directory from environment variable
    custom_dir = os.getenv("COMPUTER_CONTROL_MCP_SCREENSHOT_DIR")
    if custom_dir:
        custom_path = Path(custom_dir)
        if custom_path.exists() and custom_path.is_dir():
            return custom_path
        else:
            log(f"Warning: COMPUTER_CONTROL_MCP_SCREENSHOT_DIR path '{custom_dir}' does not exist or is not a directory. Falling back to default.")

    # Default: OS downloads directory
    if os.name == "nt":  # Windows
        import winreg

        sub_key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders"
        downloads_guid = "{374DE290-123F-4565-9164-39C4925E467B}"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub_key) as key:
            downloads_dir = winreg.QueryValueEx(key, downloads_guid)[0]
        return Path(downloads_dir)
    else:  # macOS, Linux, etc.
        return Path.home() / "Downloads"


def _should_use_wgc_by_default(window_title: str) -> bool:
    """Check if WGC should be used for a window based on environment variable patterns.
    
    Checks the COMPUTER_CONTROL_MCP_WGC_PATTERNS environment variable, which should
    contain comma-separated patterns. If any pattern matches the window title,
    WGC will be used by default.
    
    Args:
        window_title: Title of the window to check
        
    Returns:
        True if WGC should be used by default for this window, False otherwise
    """
    # Get patterns from environment variable
    patterns_str = os.getenv("COMPUTER_CONTROL_MCP_WGC_PATTERNS")
    if not patterns_str:
        return False
    
    # Split patterns by comma and trim whitespace
    patterns = [pattern.strip().lower() for pattern in patterns_str.split(",") if pattern.strip()]
    
    # Convert window title to lowercase for case-insensitive matching
    title_lower = window_title.lower()
    
    # Check if any pattern matches
    for pattern in patterns:
        if pattern in title_lower:
            log(f"Window '{window_title}' matches WGC pattern: {pattern}")
            return True
    
    return False


def _mss_screenshot(region=None):
    """Take a screenshot using mss and return PIL Image.

    Args:
        region: Optional tuple (left, top, width, height) for region capture

    Returns:
        PIL Image object
    """
    with mss.mss() as sct:
        if region is None:
            # Full screen screenshot
            monitor = sct.monitors[0]  # All monitors combined
        else:
            # Region screenshot
            left, top, width, height = region
            monitor = {
                "left": left,
                "top": top,
                "width": width,
                "height": height,
            }

        screenshot = sct.grab(monitor)
        # Convert to PIL Image
        return PILImage.frombytes(
            "RGB", screenshot.size, screenshot.bgra, "raw", "BGRX"
        )


def _wgc_screenshot(window_title: str) -> Optional[Tuple[bytes, int, int]]:
    """Capture a window using Windows Graphics Capture API.
    
    Args:
        window_title: Title of the window to capture
        
    Returns:
        Tuple of (image_bytes, width, height) or None if failed
    """
    if not WGC_AVAILABLE:
        log("Windows Graphics Capture API not available")
        return None
        
    captured_frame = {"data": None, "width": 0, "height": 0, "error": None}
    capture_event = threading.Event()

    try:
        capture = WindowsCapture(
            cursor_capture=False,
            draw_border=False,
            monitor_index=None,
            window_name=window_title,
        )

        @capture.event
        def on_frame_arrived(frame: Frame, capture_control: InternalCaptureControl):
            try:
                # Save frame to temp file, then read it back
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                    tmp_path = tmp.name

                frame.save_as_image(tmp_path)

                with open(tmp_path, "rb") as f:
                    captured_frame["data"] = f.read()

                # Get dimensions from the saved image
                with PILImage.open(tmp_path) as img:
                    captured_frame["width"] = img.width
                    captured_frame["height"] = img.height

                os.unlink(tmp_path)
            except Exception as e:
                captured_frame["error"] = str(e)
            finally:
                capture_control.stop()
                capture_event.set()

        @capture.event
        def on_closed():
            capture_event.set()

        # Start capture in a thread
        def run_capture():
            try:
                capture.start()
            except Exception as e:
                captured_frame["error"] = str(e)
                capture_event.set()

        thread = threading.Thread(target=run_capture, daemon=True)
        thread.start()

        # Wait for frame (with timeout)
        if not capture_event.wait(timeout=5.0):
            captured_frame["error"] = "Capture timed out"

        if captured_frame["error"]:
            log(f"WGC capture error: {captured_frame['error']}")
            return None

        if captured_frame["data"] is None:
            log("No frame captured with WGC")
            return None

        return captured_frame["data"], captured_frame["width"], captured_frame["height"]

    except Exception as e:
        log(f"WGC capture failed: {e}")
        return None


def save_image_to_downloads(
    image, prefix: str = "screenshot", directory: Path = None
) -> Tuple[str, bytes]:
    """Save an image to the downloads directory and return its absolute path.

    Args:
        image: Either a PIL Image object or MCP Image object
        prefix: Prefix for the filename (default: 'screenshot')
        directory: Optional directory to save the image to

    Returns:
        Tuple of (absolute_path, image_data_bytes)
    """
    # Create a unique filename with timestamp
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    unique_id = str(uuid.uuid4())[:8]
    filename = f"{prefix}_{timestamp}_{unique_id}.png"

    # Get downloads directory
    downloads_dir = directory or get_downloads_dir()
    filepath = downloads_dir / filename

    # Handle different image types
    if hasattr(image, "save"):  # PIL Image
        image.save(filepath)
        # Also get the bytes for returning
        img_byte_arr = BytesIO()
        image.save(img_byte_arr, format="PNG")
        img_bytes = img_byte_arr.getvalue()
    elif hasattr(image, "data"):  # MCP Image
        img_bytes = image.data
        with open(filepath, "wb") as f:
            f.write(img_bytes)
    else:
        raise TypeError("Unsupported image type")

    log(f"Saved image to {filepath}")
    return str(filepath.absolute()), img_bytes


def _find_matching_window(
    windows: any,
    title_pattern: str = None,
    use_regex: bool = False,
    threshold: int = 10,
) -> Optional[Dict[str, Any]]:
    """Helper function to find a matching window based on title pattern.

    Args:
        windows: List of window dictionaries
        title_pattern: Pattern to match window title
        use_regex: If True, treat the pattern as a regex, otherwise use fuzzy matching
        threshold: Minimum score (0-100) required for a fuzzy match

    Returns:
        The best matching window or None if no match found
    """
    if not title_pattern:
        log("No title pattern provided, returning None")
        return None

    # For regex matching
    if use_regex:
        for window in windows:
            if re.search(title_pattern, window["title"], re.IGNORECASE):
                log(f"Regex match found: {window['title']}")
                return window
        return None

    # For fuzzy matching using fuzzywuzzy
    # Extract all window titles
    window_titles = [window["title"] for window in windows]

    # Nothing to compare against: fuzzywuzzy's extractOne returns None for an
    # empty choice list, which previously blew up on the tuple unpack below.
    if not window_titles:
        log("No candidate windows to match against, returning None")
        return None

    # Use process.extractOne to find the best match
    best_match = process.extractOne(
        title_pattern, window_titles, scorer=fuzz.partial_ratio
    )
    if not best_match:
        log(f"No fuzzy match found for pattern: {title_pattern}")
        return None

    best_match_title, score = best_match
    log(f"Best fuzzy match: '{best_match_title}' with score {score}")

    # Only return if the score is above the threshold
    if score >= threshold:
        # Find the window with the matching title
        for window in windows:
            if window["title"] == best_match_title:
                return window

    return None


def _overlay_action_hint(action_name: str, action: Dict[str, Any]) -> str:
    """Describe a batch action without exposing typed text or key contents."""
    if action_name in ("move", "move_mouse", "move_to"):
        return tr(
            "hint_move_to",
            x=action.get("x"),
            y=action.get("y"),
        )
    if action_name in ("move_rel", "move_relative"):
        return tr("hint_move_mouse")
    if action_name in ("curve", "move_curve", "path"):
        points = action.get("points", [])
        return tr(
            "hint_curve",
            count=len(points) if isinstance(points, list) else 0,
        )
    if action_name in ("click", "click_screen"):
        if action.get("x") is not None and action.get("y") is not None:
            return tr(
                "hint_click_at",
                x=action.get("x"),
                y=action.get("y"),
            )
        return tr("hint_click_mouse")
    if action_name in ("double_click", "doubleclick"):
        return tr("hint_double_click")
    if action_name in ("right_click", "rightclick"):
        return tr("hint_right_click")
    if action_name in ("mouse_down", "mousedown", "down"):
        return tr("hint_press_mouse")
    if action_name in ("mouse_up", "mouseup", "up"):
        return tr("hint_release_mouse")
    if action_name in ("drag", "drag_mouse", "drag_to"):
        return tr(
            "hint_drag_to",
            x=action.get("to_x", action.get("x")),
            y=action.get("to_y", action.get("y")),
        )
    if action_name == "scroll":
        return tr(
            "hint_scroll",
            clicks=action.get("clicks", action.get("amount", 0)),
        )
    if action_name in ("type", "type_text", "write"):
        return tr(
            "hint_type_text",
            count=len(str(action.get("text", ""))),
        )
    if action_name in ("press", "press_keys", "key_press", "hotkey"):
        return tr("hint_send_keys")
    if action_name in ("key_down", "keydown"):
        return tr("hint_hold_key")
    if action_name in ("key_up", "keyup"):
        return tr("hint_release_key")
    if action_name in ("wait", "sleep", "wait_milliseconds", "delay"):
        return tr("hint_wait")
    if action_name == "activate_window":
        return tr(
            "hint_activate_window",
            title=action.get("title_pattern", action.get("title", "")),
        )
    return tr("hint_generic", action=action_name)


def _overlay_button_name(button: str) -> str:
    """Translate a mouse button name for the overlay."""
    normalized = str(button).strip().lower()
    key = {
        "left": "button_left",
        "right": "button_right",
        "middle": "button_middle",
    }.get(normalized)
    return tr(key) if key else str(button)


# --- MCP Function Handlers ---


@mcp.tool()
def click_screen(x: int, y: int) -> str:
    """Click at the specified screen coordinates."""
    try:
        with ai_activity(
            tr("click_screen"),
            tr("coordinates", x=x, y=y),
        ):
            pyautogui.click(x=x, y=y)
        return f"Successfully clicked at coordinates ({x}, {y})"
    except Exception as e:
        return f"Error clicking at coordinates ({x}, {y}): {str(e)}"


@mcp.tool()
def get_screen_size() -> Dict[str, Any]:
    """Get the current screen resolution."""
    try:
        width, height = pyautogui.size()
        return {
            "width": width,
            "height": height,
            "message": f"Screen size: {width}x{height}",
        }
    except Exception as e:
        return {"error": str(e), "message": f"Error getting screen size: {str(e)}"}


@mcp.tool()
def type_text(text: str) -> str:
    """Type the specified text at the current cursor position."""
    try:
        with ai_activity(
            tr("type_text"),
            tr("character_count", count=len(text)),
        ):
            pyautogui.typewrite(text)
        return f"Successfully typed text: {text}"
    except Exception as e:
        return f"Error typing text: {str(e)}"


@mcp.tool()
def take_screenshot(
    title_pattern: Optional[str] = None,
    use_regex: bool = False,
    threshold: int = 10,
    scale_percent_for_ocr: Optional[int] = None,
    save_to_downloads: bool = False,
    use_wgc: bool = False,
) -> Image:
    """
    Get screenshot Image as MCP Image object. If no title pattern is provided, get screenshot of entire screen and all text on the screen.

    Args:
        title_pattern: Pattern to match window title, if None, take screenshot of entire screen
        use_regex: If True, treat the pattern as a regex, otherwise best match with fuzzy matching
        threshold: Minimum score (0-100) required for a fuzzy match
        scale_percent_for_ocr: Percentage to scale the image down before processing, you wont need this most of the time unless your pc is extremely old or slow
        save_to_downloads: If True, save the screenshot to the downloads directory and return the absolute path
        use_wgc: If True, use Windows Graphics Capture API for window capture (recommended for GPU-accelerated windows)

    Returns:
        Returns a single screenshot as MCP Image object. "content type image not supported" means preview isnt supported but Image object is there and returned successfully.
    """
    activity = begin_ai_activity(
        tr("capture_screen"),
        tr("preparing_clean_capture"),
    )
    try:
        all_windows = gw.getAllWindows()

        # Convert to list of dictionaries for _find_matching_window
        windows = []
        for window in all_windows:
            if window.title:  # Only include windows with titles
                windows.append(
                    {
                        "title": window.title,
                        "window_obj": window,  # Store the actual window object
                    }
                )

        log(f"Found {len(windows)} windows")
        window = _find_matching_window(windows, title_pattern, use_regex, threshold)
        window = window["window_obj"] if window else None

        import ctypes
        import time

        # Give the indicator enough time to become visible, then remove it so
        # it cannot contaminate the screenshot or later OCR results.
        time.sleep(0.15)
        prepare_for_screenshot()

        def force_activate(window):
            """Force a window to the foreground on Windows."""
            try:
                hwnd = window._hWnd  # pywinctl window handle

                # Restore if minimized
                if window.isMinimized:
                    window.restore()
                    time.sleep(0.1)

                # Bring to top and set foreground
                ctypes.windll.user32.SetForegroundWindow(hwnd)
                ctypes.windll.user32.BringWindowToTop(hwnd)
                window.activate()  # fallback
                time.sleep(0.3)  # wait for OS to update

            except Exception as e:
                print(f"Warning: Could not force window: {e}", file=sys.stderr)

        # Take the screenshot
        if not window:
            log("No matching window found, taking screenshot of entire screen")
            screenshot = _mss_screenshot()
        else:
            try:
                # Re-fetch window handle to ensure it's valid
                window = gw.getWindowsWithTitle(window.title)[0]
                current_active_window = gw.getActiveWindow()
                log(f"Taking screenshot of window: {window.title}")

                # Determine if we should use WGC:
                # 1. If explicitly requested via use_wgc parameter
                # 2. If the window matches patterns defined in environment variable
                should_use_wgc = use_wgc or _should_use_wgc_by_default(window.title)
                
                # Try WGC capture first if requested or if it's likely a GPU-accelerated window
                if should_use_wgc and WGC_AVAILABLE:
                    log("Attempting WGC capture")
                    wgc_result = _wgc_screenshot(window.title)
                    if wgc_result:
                        image_bytes, width, height = wgc_result
                        screenshot = PILImage.open(BytesIO(image_bytes))
                        log(f"WGC capture successful: {width}x{height}")
                    else:
                        log("WGC capture failed, falling back to MSS")
                        # Fall back to MSS if WGC fails
                        if sys.platform == "win32":
                            force_activate(window)
                        else:
                            window.activate()
                        pyautogui.sleep(0.5)  # Give Windows time to focus

                        screen_width, screen_height = pyautogui.size()

                        screenshot = _mss_screenshot(
                            region=(
                                max(window.left, 0),
                                max(window.top, 0),
                                min(window.width, screen_width),
                                min(window.height, screen_height),
                            )
                        )
                else:
                    if sys.platform == "win32":
                        force_activate(window)
                    else:
                        window.activate()
                    pyautogui.sleep(0.5)  # Give Windows time to focus

                    screen_width, screen_height = pyautogui.size()

                    screenshot = _mss_screenshot(
                        region=(
                            max(window.left, 0),
                            max(window.top, 0),
                            min(window.width, screen_width),
                            min(window.height, screen_height),
                        )
                    )

                # Restore previously active window
                if current_active_window and current_active_window != window:
                    try:
                        if sys.platform == "win32":
                            force_activate(current_active_window)
                        else:
                            current_active_window.activate()
                        pyautogui.sleep(0.2)
                    except Exception as e:
                        log(f"Error restoring previous window: {str(e)}")
            except Exception as e:
                log(f"Error taking screenshot of window: {str(e)}")
                screenshot = _mss_screenshot()  # fallback to full screen

        # Create temp directory
        temp_dir = Path(tempfile.mkdtemp())

        # Save screenshot and get filepath
        filepath, _ = save_image_to_downloads(
            screenshot, prefix="screenshot", directory=temp_dir
        )

        # Create Image object from filepath
        image = Image(filepath)

        if save_to_downloads:
            log("Copying screenshot from temp to downloads")
            shutil.copy(filepath, get_downloads_dir())

        activity.update(
            tr("screenshot_complete"),
            tr("screen_returned"),
        )
        return image  # MCP Image object

    except Exception as e:
        log(f"Error in screenshot or getting UI elements: {str(e)}")
        import traceback

        stack_trace = traceback.format_exc()
        log(f"Stack trace:\n{stack_trace}")
        return f"Error in screenshot or getting UI elements: {str(e)}\nStack trace:\n{stack_trace}"
    finally:
        activity.finish(min_visible=0.7)


def is_low_spec_pc() -> bool:
    try:
        import psutil

        cpu_low = psutil.cpu_count(logical=False) < 4
        ram_low = psutil.virtual_memory().total < 8 * 1024**3
        return cpu_low or ram_low
    except Exception:
        # Fallback if psutil not available or info unavailable
        return False


def _safe_format_ocr_results(results: List[Tuple]) -> str:
    """Safely format OCR results for logging, handling Unicode characters.
    
    Args:
        results: List of OCR results tuples ([boxes], text, confidence)
        
    Returns:
        Safely formatted string representation of the results
    """
    try:
        # Try normal formatting first
        return str(results)
    except UnicodeEncodeError:
        # If that fails, create a safe representation
        safe_items = []
        for item in results:
            # Handle each component of the tuple
            boxes, text, confidence = item
            # Ensure text is safe for printing
            try:
                safe_text = str(text)
                safe_text.encode('utf-8').decode(sys.stdout.encoding or 'utf-8')
            except (UnicodeEncodeError, UnicodeDecodeError):
                # Replace problematic characters
                safe_text = text.encode('utf-8', errors='replace').decode('utf-8')
            
            safe_items.append((boxes, safe_text, confidence))
        
        return str(safe_items)
    except Exception:
        # Ultimate fallback
        return f"<OCR results with {len(results)} items>"


@mcp.tool()
def take_screenshot_with_ocr(
    title_pattern: Optional[str] = None,
    use_regex: bool = False,
    threshold: int = 10,
    scale_percent_for_ocr: Optional[int] = None,
    save_to_downloads: bool = False,
) -> str:
    """
    Get OCR text from screenshot with absolute coordinates as JSON string of List[Tuple[List[List[int]], str, float]] (returned after adding the window offset from true (0, 0) of screen to the OCR coordinates, so clicking is on-point. Recommended to click in the middle of OCR Box) and using confidence from window with the specified title pattern. If no title pattern is provided, get screenshot of entire screen and all text on the screen. Know that OCR takes around 20 seconds on an mid-spec pc at 1080p resolution.

    Args:
        title_pattern: Pattern to match window title, if None, take screenshot of entire screen
        use_regex: If True, treat the pattern as a regex, otherwise best match with fuzzy matching
        threshold: Minimum score (0-100) required for a fuzzy match
        scale_percent_for_ocr: Percentage to scale the image down before processing, you wont need this most of the time unless your pc is extremely old or slow
        save_to_downloads: If True, save the screenshot to the downloads directory and return the absolute path

    Returns:
        Returns a list of UI elements as List[Tuple[List[List[int]], str, float]] where each tuple is [[4 corners of box], text, confidence], "content type image not supported" means preview isnt supported but Image object is there.
    """
    activity = begin_ai_activity(
        tr("recognize_text"),
        tr("preparing_clean_capture"),
    )
    try:
        all_windows = gw.getAllWindows()

        # Convert to list of dictionaries for _find_matching_window
        windows = []
        for window in all_windows:
            if window.title:  # Only include windows with titles
                windows.append(
                    {
                        "title": window.title,
                        "window_obj": window,  # Store the actual window object
                    }
                )

        log(f"Found {len(windows)} windows")
        window = _find_matching_window(windows, title_pattern, use_regex, threshold)
        window = window["window_obj"] if window else None

        # Hide the indicator before the actual capture. It remains hidden while
        # OCR runs on the saved image, then visible again as processing status.
        import time

        time.sleep(0.15)
        prepare_for_screenshot()

        # Store the currently active window

        # Take the screenshot
        if not window:
            log("No matching window found, taking screenshot of entire screen")
            screenshot = _mss_screenshot()
        else:
            current_active_window = gw.getActiveWindow()
            log(f"Taking screenshot of window: {window.title}")
            # Activate the window and wait for it to be fully in focus
            try:
                window.activate()
                pyautogui.sleep(0.5)  # Wait for 0.5 seconds to ensure window is active
                screenshot = _mss_screenshot(
                    region=(window.left, window.top, window.width, window.height)
                )
                # Restore the previously active window
                if current_active_window:
                    try:
                        current_active_window.activate()
                        pyautogui.sleep(
                            0.2
                        )  # Wait a bit to ensure previous window is restored
                    except Exception as e:
                        log(f"Error restoring previous window: {str(e)}")
            except Exception as e:
                log(f"Error taking screenshot of window: {str(e)}")
                return f"Error taking screenshot of window: {str(e)}"

        activity.update(
            tr("recognize_text"),
            tr("ocr_processing"),
        )

        # Create temp directory
        temp_dir = Path(tempfile.mkdtemp())

        # Save screenshot and get filepath
        filepath, _ = save_image_to_downloads(
            screenshot, prefix="screenshot", directory=temp_dir
        )

        # Create Image object from filepath
        image = Image(filepath)

        # Copy from temp to downloads
        if save_to_downloads:
            log("Copying screenshot from temp to downloads")
            shutil.copy(filepath, get_downloads_dir())

        image_path = image.path
        img = cv2.imread(image_path)

        if img is None:
            log(f"Error: Failed to read image from {image_path}")
            return f"Error: Failed to read image from {image_path}"

        if scale_percent_for_ocr is None:
            # Calculate percent to scale height to 360 pixels
            scale_percent_for_ocr = 100  # 360 / img.shape[0] * 100

        # Validate scale_percent_for_ocr
        if scale_percent_for_ocr <= 0:
            log(f"Error: scale_percent_for_ocr must be greater than 0, got {scale_percent_for_ocr}")
            return f"Error: scale_percent_for_ocr must be greater than 0, got {scale_percent_for_ocr}"

        # Lower down resolution before processing
        width = int(img.shape[1] * scale_percent_for_ocr / 100)
        height = int(img.shape[0] * scale_percent_for_ocr / 100)
        
        # Ensure dimensions are at least 1 pixel
        width = max(1, width)
        height = max(1, height)
        
        dim = (width, height)
        log(f"Resizing image from {img.shape[1]}x{img.shape[0]} to {width}x{height} (scale: {scale_percent_for_ocr}%)")
        resized_img = cv2.resize(img, dim, interpolation=cv2.INTER_AREA)
        # save resized image to pwd
        # cv2.imwrite("resized_img.png", resized_img)

        output = engine(resized_img)
        boxes = output.boxes
        txts = output.txts
        scores = output.scores
        zipped_results = list(zip(boxes, txts, scores))
        zipped_results = [
            (
                box.tolist(),
                text,
                float(score),
            )  # convert np.array -> list, ensure score is float
            for box, text, score in zipped_results
        ]
        log(f"Found {len(zipped_results)} text items in OCR result.")
        # Use safe formatting for OCR results to prevent Unicode encoding errors
        log(f"First 5 items: {_safe_format_ocr_results(zipped_results[:5])}")
        activity.update(
            tr("recognition_complete"),
            tr("text_regions_found", count=len(zipped_results)),
        )
        return (
            ",\n".join([str(item) for item in zipped_results])
            if zipped_results
            else "No text found"
        )

    except Exception as e:
        log(f"Error in screenshot or getting UI elements: {str(e)}")
        import traceback

        stack_trace = traceback.format_exc()
        log(f"Stack trace:\n{stack_trace}")
        return f"Error in screenshot or getting UI elements: {str(e)}\nStack trace:\n{stack_trace}"
    finally:
        activity.finish(min_visible=0.7)


@mcp.tool()
def move_mouse(
    x: int,
    y: int,
    smooth: bool = True,
    duration: float = 0.25,
) -> str:
    """
    Move the mouse to the specified screen coordinates.

    Args:
        x: Target X screen coordinate
        y: Target Y screen coordinate
        smooth: If True, smoothly glide the cursor; if False, move instantly (default: True)
        duration: Duration of movement in seconds (default: 0.25 when smooth=True, 0.0 when False)
    """
    ensure_interactive_desktop()
    try:
        actual_duration = duration if smooth else 0.0
        tween = pyautogui.easeInOutQuad if smooth else pyautogui.linear
        with ai_activity(
            tr("move_mouse"),
            tr("coordinates", x=x, y=y),
        ):
            pyautogui.moveTo(x=x, y=y, duration=actual_duration, tween=tween)
        return f"Successfully moved mouse to coordinates ({x}, {y})"
    except Exception as e:
        return f"Error moving mouse to coordinates ({x}, {y}): {str(e)}"


@mcp.tool()
def mouse_down(button: str = "left") -> str:
    """Hold down a mouse button ('left', 'right', 'middle')."""
    try:
        with ai_activity(
            tr("press_mouse"),
            tr(
                "mouse_button",
                button=_overlay_button_name(button),
            ),
        ):
            pyautogui.mouseDown(button=button)
        return f"Held down {button} mouse button"
    except Exception as e:
        return f"Error holding {button} mouse button: {str(e)}"


@mcp.tool()
def mouse_up(button: str = "left") -> str:
    """Release a mouse button ('left', 'right', 'middle')."""
    try:
        with ai_activity(
            tr("release_mouse"),
            tr(
                "mouse_button",
                button=_overlay_button_name(button),
            ),
        ):
            pyautogui.mouseUp(button=button)
        return f"Released {button} mouse button"
    except Exception as e:
        return f"Error releasing {button} mouse button: {str(e)}"


@mcp.tool()
async def drag_mouse(
    from_x: int, from_y: int, to_x: int, to_y: int, duration: float = 0.5
) -> str:
    """
    Drag the mouse from one position to another.

    Args:
        from_x: Starting X coordinate
        from_y: Starting Y coordinate
        to_x: Ending X coordinate
        to_y: Ending Y coordinate
        duration: Duration of the drag in seconds (default: 0.5)

    Returns:
        Success or error message
    """
    try:
        with ai_activity(
            tr("drag_mouse"),
            f"({from_x}, {from_y}) → ({to_x}, {to_y})",
        ):
            # First move to the starting position
            pyautogui.moveTo(x=from_x, y=from_y)
            # Then drag to the destination
            log("starting drag")
            await asyncio.to_thread(
                pyautogui.dragTo, x=to_x, y=to_y, duration=duration
            )
            log("done drag")
        return f"Successfully dragged from ({from_x}, {from_y}) to ({to_x}, {to_y})"
    except Exception as e:
        return f"Error dragging from ({from_x}, {from_y}) to ({to_x}, {to_y}): {str(e)}"


import pyautogui
from typing import Union, List


@mcp.tool()
def key_down(key: str) -> str:
    """Hold down a specific keyboard key until released."""
    try:
        with ai_activity(
            tr("hold_key"),
            tr("holding_key"),
        ):
            pyautogui.keyDown(key)
        return f"Held down key: {key}"
    except Exception as e:
        return f"Error holding key {key}: {str(e)}"


@mcp.tool()
def key_up(key: str) -> str:
    """Release a specific keyboard key."""
    try:
        with ai_activity(
            tr("release_key"),
            tr("releasing_key"),
        ):
            pyautogui.keyUp(key)
        return f"Released key: {key}"
    except Exception as e:
        return f"Error releasing key {key}: {str(e)}"


@mcp.tool()
def press_keys(keys: Union[str, List[Union[str, List[str]]]]) -> str:
    """
    Press keyboard keys.

    Args:
        keys:
            - Single key as string (e.g., "enter")
            - Sequence of keys as list (e.g., ["a", "b", "c"])
            - Key combinations as nested list (e.g., [["ctrl", "c"], ["alt", "tab"]])

    Examples:
        press_keys("enter")
        press_keys(["a", "b", "c"])
        press_keys([["ctrl", "c"], ["alt", "tab"]])
    """
    try:
        with ai_activity(
            tr("send_keys"),
            tr("operating_window"),
        ):
            if isinstance(keys, str):
                # Single key
                pyautogui.press(keys)
                return f"Pressed single key: {keys}"

            elif isinstance(keys, list):
                for item in keys:
                    if isinstance(item, str):
                        # Sequential key press
                        pyautogui.press(item)
                    elif isinstance(item, list):
                        # Key combination (e.g., ctrl+c)
                        pyautogui.hotkey(*item)
                    else:
                        return f"Invalid key format: {item}"
                return f"Successfully pressed keys sequence: {keys}"

            else:
                return "Invalid input: must be str or list"

    except Exception as e:
        return f"Error pressing keys {keys}: {str(e)}"


@mcp.tool()
def list_windows() -> List[Dict[str, Any]]:
    """List all open windows on the system."""
    try:
        windows = gw.getAllWindows()
        result = []
        for window in windows:
            if window.title:  # Only include windows with titles
                result.append(
                    {
                        "title": window.title,
                        "left": window.left,
                        "top": window.top,
                        "width": window.width,
                        "height": window.height,
                        "is_active": window.isActive,
                        "is_visible": window.visible,
                        "is_minimized": window.isMinimized,
                        "is_maximized": window.isMaximized,
                        # "screenshot": pyautogui.screenshot(
                        #     region=(
                        #         window.left,
                        #         window.top,
                        #         window.width,
                        #         window.height,
                        #     )
                        # ),
                    }
                )
        return result
    except Exception as e:
        log(f"Error listing windows: {str(e)}")
        return [{"error": str(e)}]


@mcp.tool()
def wait_milliseconds(milliseconds: int) -> str:
    """
    Wait for a specified number of milliseconds.
    
    Args:
        milliseconds: Number of milliseconds to wait
        
    Returns:
        Success message after waiting
    """
    try:
        import time
        seconds = milliseconds / 1000.0
        with ai_activity(
            tr("wait_response"),
            tr("wait_milliseconds", milliseconds=milliseconds),
        ):
            time.sleep(seconds)
        return f"Successfully waited for {milliseconds} milliseconds"
    except Exception as e:
        return f"Error waiting for {milliseconds} milliseconds: {str(e)}"


@mcp.tool()
def activate_window(
    title_pattern: str, use_regex: bool = False, threshold: int = 60
) -> str:
    """
    Activate a window (bring it to the foreground) by matching its title.

    Args:
        title_pattern: Pattern to match window title
        use_regex: If True, treat the pattern as a regex, otherwise use fuzzy matching
        threshold: Minimum score (0-100) required for a fuzzy match

    Returns:
        Success or error message
    """
    try:
        with ai_activity(
            tr("activate_window"),
            title_pattern,
        ):
            # Get all windows
            all_windows = gw.getAllWindows()

            # Convert to list of dictionaries for _find_matching_window
            windows = []
            for window in all_windows:
                if window.title:  # Only include windows with titles
                    windows.append(
                        {
                            "title": window.title,
                            "window_obj": window,  # Store the actual window object
                        }
                    )

            # Find matching window using our improved function
            matched_window_dict = _find_matching_window(
                windows, title_pattern, use_regex, threshold
            )

            if not matched_window_dict:
                log(f"No window found matching pattern: {title_pattern}")
                return f"Error: No window found matching pattern: {title_pattern}"

            # Get the actual window object
            matched_window = matched_window_dict["window_obj"]

            # Activate the window. pywinctl's activate() returns whether the window
            # is the active one afterwards; wait=True makes it poll briefly for that
            # to become true instead of sampling before the activation lands.
            try:
                activated = matched_window.activate(wait=True)
            except TypeError:
                # Other backends (e.g. pygetwindow) do not accept a wait argument.
                activated = matched_window.activate()

            # Only report failure when the backend explicitly said False. Backends
            # that return None give us no verdict, so we cannot claim a failure.
            if activated is False:
                log(f"Activation not confirmed for window: '{matched_window.title}'")
                return (
                    f"Error: Could not activate window: '{matched_window.title}'. "
                    "It may have closed or refused focus."
                )

        return f"Successfully activated window: '{matched_window.title}'"
    except Exception as e:
        log(f"Error activating window: {str(e)}")
        return f"Error activating window: {str(e)}"



@mcp.tool()
async def execute_actions(
    actions: List[Dict[str, Any]],
    fail_fast: bool = True,
    failsafe: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Execute a batch/sequence of computer control actions in a single tool call.
    Ideal for fluid curves, multi-step macros, gestures, and reducing round-trip latency.

    Supported action types (via 'type' or 'action'):
    - "move" / "move_mouse": {"type": "move", "x": int, "y": int, "duration": float (optional)}
    - "move_rel": {"type": "move_rel", "x_offset": int, "y_offset": int, "duration": float (optional)}
    - "curve" / "move_curve": {"type": "curve", "points": [[x, y], ...], "interval_ms": int (optional, default 5)}
    - "click" / "click_screen": {"type": "click", "x": int (optional), "y": int (optional), "button": "left"|"right"|"middle", "clicks": int (default 1), "interval": float (default 0.0)}
    - "double_click": {"type": "double_click", "x": int (optional), "y": int (optional), "button": "left"}
    - "right_click": {"type": "right_click", "x": int (optional), "y": int (optional)}
    - "mouse_down": {"type": "mouse_down", "button": "left"|"right"|"middle"}
    - "mouse_up": {"type": "mouse_up", "button": "left"|"right"|"middle"}
    - "drag" / "drag_mouse": {"type": "drag", "from_x": int (optional), "from_y": int (optional), "to_x": int, "to_y": int, "duration": float (default 0.5), "button": "left"}
    - "scroll": {"type": "scroll", "clicks": int, "x": int (optional), "y": int (optional)}
    - "type" / "type_text": {"type": "type", "text": str, "interval": float (default 0.0)}
    - "press" / "press_keys": {"type": "press", "keys": str | list}
    - "hotkey": {"type": "hotkey", "keys": list[str]}
    - "key_down": {"type": "key_down", "key": str}
    - "key_up": {"type": "key_up", "key": str}
    - "wait" / "sleep": {"type": "wait", "milliseconds": int (optional), "seconds": float (optional)}
    - "activate_window": {"type": "activate_window", "title_pattern": str, "use_regex": bool, "threshold": int}

    Args:
        actions: Sequential list of action objects to execute.
        fail_fast: If True (default), stops on first failed action. If False, continues executing remaining actions.
        failsafe: Optional bool to override pyautogui.FAILSAFE during execution.

    Returns:
        A dictionary with 'success', 'executed_count', 'total_actions', and 'results' containing per-action status.
    """
    ensure_interactive_desktop()
    activity = begin_ai_activity(
        tr("execute_automation"),
        tr("action_count", count=len(actions)),
    )
    old_failsafe = pyautogui.FAILSAFE
    if failsafe is not None:
        pyautogui.FAILSAFE = failsafe

    try:
        results: List[Dict[str, Any]] = []
        executed_count = 0

        for idx, act in enumerate(actions):
            if not isinstance(act, dict):
                err = f"Action at index {idx} must be a dictionary, got {type(act).__name__}"
                results.append({"index": idx, "success": False, "error": err})
                if fail_fast:
                    return {
                        "success": False,
                        "executed_count": executed_count,
                        "total_actions": len(actions),
                        "results": results,
                    }
                continue

            raw_action = act.get("type") or act.get("action")
            if not raw_action:
                err = f"Action at index {idx} missing 'type' or 'action' field"
                results.append({"index": idx, "success": False, "error": err})
                if fail_fast:
                    return {
                        "success": False,
                        "executed_count": executed_count,
                        "total_actions": len(actions),
                        "results": results,
                    }
                continue

            action_name = str(raw_action).strip().lower()
            activity.update(
                tr("ai_operating"),
                f"{idx + 1}/{len(actions)} · {_overlay_action_hint(action_name, act)}",
            )

            try:
                if action_name in ("move", "move_mouse", "move_to"):
                    x = int(act["x"])
                    y = int(act["y"])
                    smooth = bool(act.get("smooth", True))
                    if "duration" in act:
                        duration = float(act["duration"])
                    else:
                        duration = 0.25 if smooth else 0.0
                    tween = pyautogui.easeInOutQuad if smooth else pyautogui.linear
                    pyautogui.moveTo(x=x, y=y, duration=duration, tween=tween)
                    results.append({"index": idx, "action": action_name, "success": True, "details": f"Moved to ({x}, {y})"})

                elif action_name in ("move_rel", "move_relative"):
                    x_offset = int(act.get("x_offset", act.get("dx", 0)))
                    y_offset = int(act.get("y_offset", act.get("dy", 0)))
                    duration = float(act.get("duration", 0.0))
                    pyautogui.moveRel(xOffset=x_offset, yOffset=y_offset, duration=duration)
                    results.append({"index": idx, "action": action_name, "success": True, "details": f"Moved relative by ({x_offset}, {y_offset})"})

                elif action_name in ("curve", "move_curve", "path"):
                    points = act.get("points", [])
                    interval_ms = act.get("interval_ms")
                    if interval_ms is not None:
                        delay = max(0.0, float(interval_ms) / 1000.0)
                    else:
                        delay = float(act.get("interval", act.get("delay", 0.005)))

                    count_pts = 0
                    for pt in points:
                        if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                            px, py = int(pt[0]), int(pt[1])
                        elif isinstance(pt, dict) and "x" in pt and "y" in pt:
                            px, py = int(pt["x"]), int(pt["y"])
                        else:
                            continue
                        pyautogui.moveTo(px, py)
                        count_pts += 1
                        if delay > 0:
                            await asyncio.sleep(delay)
                    results.append({"index": idx, "action": action_name, "success": True, "details": f"Followed curve with {count_pts} points"})

                elif action_name in ("click", "click_screen"):
                    x = act.get("x")
                    y = act.get("y")
                    button = str(act.get("button", "left")).lower()
                    clicks = int(act.get("clicks", 1))
                    interval = float(act.get("interval", 0.0))
                    if x is not None and y is not None:
                        pyautogui.click(x=int(x), y=int(y), clicks=clicks, interval=interval, button=button)
                    else:
                        pyautogui.click(clicks=clicks, interval=interval, button=button)
                    results.append({"index": idx, "action": action_name, "success": True, "details": f"Clicked ({button}, {clicks}x)"})

                elif action_name in ("double_click", "doubleclick"):
                    x = act.get("x")
                    y = act.get("y")
                    button = str(act.get("button", "left")).lower()
                    if x is not None and y is not None:
                        pyautogui.doubleClick(x=int(x), y=int(y), button=button)
                    else:
                        pyautogui.doubleClick(button=button)
                    results.append({"index": idx, "action": action_name, "success": True, "details": "Double-clicked"})

                elif action_name in ("right_click", "rightclick"):
                    x = act.get("x")
                    y = act.get("y")
                    if x is not None and y is not None:
                        pyautogui.rightClick(x=int(x), y=int(y))
                    else:
                        pyautogui.rightClick()
                    results.append({"index": idx, "action": action_name, "success": True, "details": "Right-clicked"})

                elif action_name in ("mouse_down", "mousedown", "down"):
                    button = str(act.get("button", "left")).lower()
                    pyautogui.mouseDown(button=button)
                    results.append({"index": idx, "action": action_name, "success": True, "details": f"Mouse down ({button})"})

                elif action_name in ("mouse_up", "mouseup", "up"):
                    button = str(act.get("button", "left")).lower()
                    pyautogui.mouseUp(button=button)
                    results.append({"index": idx, "action": action_name, "success": True, "details": f"Mouse up ({button})"})

                elif action_name in ("drag", "drag_mouse", "drag_to"):
                    from_x = act.get("from_x")
                    from_y = act.get("from_y")
                    to_x = int(act.get("to_x", act.get("x", 0)))
                    to_y = int(act.get("to_y", act.get("y", 0)))
                    duration = float(act.get("duration", 0.5))
                    button = str(act.get("button", "left")).lower()
                    if from_x is not None and from_y is not None:
                        pyautogui.moveTo(x=int(from_x), y=int(from_y))
                    await asyncio.to_thread(pyautogui.dragTo, x=to_x, y=to_y, duration=duration, button=button)
                    results.append({"index": idx, "action": action_name, "success": True, "details": f"Dragged to ({to_x}, {to_y})"})

                elif action_name in ("scroll",):
                    clicks = int(act.get("clicks", act.get("amount", act.get("delta_y", 0))))
                    x = act.get("x")
                    y = act.get("y")
                    if x is not None and y is not None:
                        pyautogui.scroll(clicks, x=int(x), y=int(y))
                    else:
                        pyautogui.scroll(clicks)
                    results.append({"index": idx, "action": action_name, "success": True, "details": f"Scrolled {clicks} clicks"})

                elif action_name in ("type", "type_text", "write"):
                    text = str(act.get("text", ""))
                    interval = float(act.get("interval", 0.0))
                    pyautogui.typewrite(text, interval=interval)
                    results.append({"index": idx, "action": action_name, "success": True, "details": f"Typed text ({len(text)} chars)"})

                elif action_name in ("press", "press_keys", "key_press"):
                    keys = act.get("keys", act.get("key"))
                    if isinstance(keys, str):
                        pyautogui.press(keys)
                    elif isinstance(keys, list):
                        for item in keys:
                            if isinstance(item, str):
                                pyautogui.press(item)
                            elif isinstance(item, list):
                                pyautogui.hotkey(*item)
                    results.append({"index": idx, "action": action_name, "success": True, "details": f"Pressed keys: {keys}"})

                elif action_name in ("hotkey",):
                    keys = act.get("keys", act.get("key", []))
                    if isinstance(keys, list):
                        pyautogui.hotkey(*keys)
                    elif isinstance(keys, str):
                        pyautogui.hotkey(keys)
                    results.append({"index": idx, "action": action_name, "success": True, "details": f"Triggered hotkey: {keys}"})

                elif action_name in ("key_down", "keydown"):
                    key = str(act.get("key", ""))
                    pyautogui.keyDown(key)
                    results.append({"index": idx, "action": action_name, "success": True, "details": f"Key down: {key}"})

                elif action_name in ("key_up", "keyup"):
                    key = str(act.get("key", ""))
                    pyautogui.keyUp(key)
                    results.append({"index": idx, "action": action_name, "success": True, "details": f"Key up: {key}"})

                elif action_name in ("wait", "sleep", "wait_milliseconds", "delay"):
                    ms = act.get("milliseconds", act.get("ms"))
                    if ms is not None:
                        wait_secs = max(0.0, float(ms) / 1000.0)
                    else:
                        wait_secs = max(0.0, float(act.get("seconds", act.get("duration", 0.0))))
                    if wait_secs > 0:
                        await asyncio.sleep(wait_secs)
                    results.append({"index": idx, "action": action_name, "success": True, "details": f"Waited {wait_secs}s"})

                elif action_name in ("activate_window",):
                    title_pattern = str(act.get("title_pattern", act.get("title", "")))
                    use_regex = bool(act.get("use_regex", False))
                    threshold = int(act.get("threshold", 60))
                    res = activate_window(title_pattern=title_pattern, use_regex=use_regex, threshold=threshold)
                    is_err = "Error:" in res
                    results.append({"index": idx, "action": action_name, "success": not is_err, "details": res})
                    if is_err and fail_fast:
                        return {
                            "success": False,
                            "executed_count": executed_count,
                            "total_actions": len(actions),
                            "results": results,
                        }

                else:
                    err = f"Unknown action type: '{action_name}'"
                    results.append({"index": idx, "action": action_name, "success": False, "error": err})
                    if fail_fast:
                        return {
                            "success": False,
                            "executed_count": executed_count,
                            "total_actions": len(actions),
                            "results": results,
                        }

                executed_count += 1

            except Exception as e:
                err = f"Error executing '{action_name}' at index {idx}: {str(e)}"
                log(err)
                results.append({"index": idx, "action": action_name, "success": False, "error": err})
                if fail_fast:
                    return {
                        "success": False,
                        "executed_count": executed_count,
                        "total_actions": len(actions),
                        "results": results,
                    }

        all_success = all(r.get("success", False) for r in results)
        return {
            "success": all_success,
            "executed_count": executed_count,
            "total_actions": len(actions),
            "results": results,
        }
    finally:
        pyautogui.FAILSAFE = old_failsafe
        activity.finish(min_visible=0.7)



def main():
    """Main entry point for the MCP server."""
    pyautogui.FAILSAFE = True

    if WGC_AVAILABLE:
        log("Windows Graphics Capture API is available for enhanced window capture")
        # Check if any WGC patterns are configured
        wgc_patterns = os.getenv("COMPUTER_CONTROL_MCP_WGC_PATTERNS")
        if wgc_patterns:
            patterns = [p.strip() for p in wgc_patterns.split(",") if p.strip()]
            log(f"WGC patterns configured: {patterns}")
    else:
        log("Windows Graphics Capture API not available. Using standard capture methods.")

    try:
        # Run the server
        log("Computer Control MCP Server Started...")
        mcp.run()

    except KeyboardInterrupt:
        log("Server shutting down...")
    except Exception as e:
        log(f"Error: {str(e)}")
    finally:
        shutdown_overlay()


if __name__ == "__main__":
    main()
