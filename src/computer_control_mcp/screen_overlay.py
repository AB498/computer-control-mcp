"""On-screen activity indicator for computer-control actions.

The overlay is intentionally implemented with Tkinter so the MCP keeps its
existing dependency set.  It uses a transparent, click-through Windows window:
the desktop remains usable while the green border and status card are visible.
"""

from __future__ import annotations

import atexit
import ctypes
import locale
import os
import queue
import re
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator, Optional


_ENABLE_ENV = "COMPUTER_CONTROL_MCP_OVERLAY"
_TEXT_ENV = "COMPUTER_CONTROL_MCP_OVERLAY_TEXT"
_TRANSPARENT_COLOR = "#010203"
_GREEN = "#22C55E"
_PANEL_BG = "#0B1220"
_TEXT = "#F0FDF4"
_MUTED_TEXT = "#A7F3D0"

_SUPPORTED_LANGUAGES = ("en", "zh", "ja", "ru", "ko", "es", "fr", "de")
_ui_language: Optional[str] = None
_language_lock = threading.Lock()

_TRANSLATIONS = {
    "en": {
        "overlay_title": "AI is controlling this computer",
        "coordinates": "Coordinates ({x}, {y})",
        "click_screen": "Click screen",
        "type_text": "Type text",
        "character_count": "{count} characters",
        "capture_screen": "Capture screen",
        "preparing_clean_capture": "Preparing a clean capture without the overlay",
        "screenshot_complete": "Screenshot complete",
        "screen_returned": "Screen image returned to AI",
        "recognize_text": "Recognize screen text",
        "ocr_processing": "OCR is processing the screen",
        "recognition_complete": "Recognition complete",
        "text_regions_found": "{count} text regions found",
        "move_mouse": "Move mouse",
        "press_mouse": "Press mouse button",
        "release_mouse": "Release mouse button",
        "mouse_button": "{button}",
        "button_left": "left",
        "button_right": "right",
        "button_middle": "middle",
        "drag_mouse": "Drag mouse",
        "hold_key": "Hold keyboard key",
        "holding_key": "AI is holding the key",
        "release_key": "Release keyboard key",
        "releasing_key": "AI is releasing the key",
        "send_keys": "Send keyboard keys",
        "operating_window": "AI is operating the current window",
        "wait_response": "Wait for the page to respond",
        "wait_milliseconds": "{milliseconds} ms",
        "activate_window": "Activate window",
        "execute_automation": "Execute automated actions",
        "action_count": "{count} actions",
        "ai_operating": "AI is operating the computer",
        "hint_move_to": "Move mouse to ({x}, {y})",
        "hint_move_mouse": "Move mouse",
        "hint_curve": "Move mouse along a path ({count} points)",
        "hint_click_at": "Click screen ({x}, {y})",
        "hint_click_mouse": "Click mouse",
        "hint_double_click": "Double-click mouse",
        "hint_right_click": "Right-click mouse",
        "hint_press_mouse": "Press mouse button",
        "hint_release_mouse": "Release mouse button",
        "hint_drag_to": "Drag to ({x}, {y})",
        "hint_scroll": "Scroll {clicks} steps",
        "hint_type_text": "Type text ({count} characters)",
        "hint_send_keys": "Send keyboard keys",
        "hint_hold_key": "Hold keyboard key",
        "hint_release_key": "Release keyboard key",
        "hint_wait": "Wait for the page to respond",
        "hint_activate_window": "Activate window: {title}",
        "hint_generic": "Perform action: {action}",
    },
    "zh": {
        "overlay_title": "AI 正在操作电脑",
        "coordinates": "坐标 ({x}, {y})",
        "click_screen": "点击屏幕",
        "type_text": "输入文字",
        "character_count": "{count} 个字符",
        "capture_screen": "截取屏幕",
        "preparing_clean_capture": "正在准备无提示层的干净截图",
        "screenshot_complete": "截图完成",
        "screen_returned": "屏幕画面已返回给 AI",
        "recognize_text": "识别屏幕文字",
        "ocr_processing": "OCR 正在处理画面",
        "recognition_complete": "识别完成",
        "text_regions_found": "找到 {count} 个文字区域",
        "move_mouse": "移动鼠标",
        "press_mouse": "按住鼠标",
        "release_mouse": "松开鼠标",
        "mouse_button": "{button}",
        "button_left": "左键",
        "button_right": "右键",
        "button_middle": "中键",
        "drag_mouse": "拖动鼠标",
        "hold_key": "按住键盘按键",
        "holding_key": "AI 正在保持按键",
        "release_key": "松开键盘按键",
        "releasing_key": "AI 正在释放按键",
        "send_keys": "发送键盘按键",
        "operating_window": "AI 正在操作当前窗口",
        "wait_response": "等待页面响应",
        "wait_milliseconds": "{milliseconds} 毫秒",
        "activate_window": "激活窗口",
        "execute_automation": "执行自动化操作",
        "action_count": "共 {count} 个动作",
        "ai_operating": "AI 正在操作电脑",
        "hint_move_to": "移动鼠标至 ({x}, {y})",
        "hint_move_mouse": "移动鼠标",
        "hint_curve": "沿路径移动鼠标（{count} 个点）",
        "hint_click_at": "点击屏幕 ({x}, {y})",
        "hint_click_mouse": "点击鼠标",
        "hint_double_click": "双击鼠标",
        "hint_right_click": "右键点击",
        "hint_press_mouse": "按住鼠标",
        "hint_release_mouse": "松开鼠标",
        "hint_drag_to": "拖动至 ({x}, {y})",
        "hint_scroll": "滚动 {clicks} 格",
        "hint_type_text": "输入文字（{count} 个字符）",
        "hint_send_keys": "发送键盘按键",
        "hint_hold_key": "按住键盘按键",
        "hint_release_key": "松开键盘按键",
        "hint_wait": "等待页面响应",
        "hint_activate_window": "激活窗口：{title}",
        "hint_generic": "执行动作：{action}",
    },
    "ja": {
        "overlay_title": "AIがこのコンピューターを操作しています",
        "coordinates": "座標 ({x}, {y})",
        "click_screen": "画面をクリック",
        "type_text": "テキストを入力",
        "character_count": "{count} 文字",
        "capture_screen": "画面をキャプチャ",
        "preparing_clean_capture": "オーバーレイなしのクリーンなキャプチャを準備中",
        "screenshot_complete": "スクリーンショット完了",
        "screen_returned": "画面画像をAIに返しました",
        "recognize_text": "画面内のテキストを認識",
        "ocr_processing": "OCRが画面を処理しています",
        "recognition_complete": "認識完了",
        "text_regions_found": "{count} 個のテキスト領域を検出",
        "move_mouse": "マウスを移動",
        "press_mouse": "マウスボタンを押す",
        "release_mouse": "マウスボタンを離す",
        "mouse_button": "{button}",
        "button_left": "左ボタン",
        "button_right": "右ボタン",
        "button_middle": "中央ボタン",
        "drag_mouse": "マウスをドラッグ",
        "hold_key": "キーボードキーを押し続ける",
        "holding_key": "AIがキーを押し続けています",
        "release_key": "キーボードキーを離す",
        "releasing_key": "AIがキーを離しています",
        "send_keys": "キーボードキーを送信",
        "operating_window": "AIが現在のウィンドウを操作しています",
        "wait_response": "画面の応答を待機",
        "wait_milliseconds": "{milliseconds} ミリ秒",
        "activate_window": "ウィンドウをアクティブ化",
        "execute_automation": "自動操作を実行",
        "action_count": "{count} 個のアクション",
        "ai_operating": "AIがコンピューターを操作しています",
        "hint_move_to": "マウスを ({x}, {y}) へ移動",
        "hint_move_mouse": "マウスを移動",
        "hint_curve": "パスに沿ってマウスを移動（{count} 点）",
        "hint_click_at": "画面をクリック ({x}, {y})",
        "hint_click_mouse": "マウスをクリック",
        "hint_double_click": "マウスをダブルクリック",
        "hint_right_click": "右クリック",
        "hint_press_mouse": "マウスボタンを押す",
        "hint_release_mouse": "マウスボタンを離す",
        "hint_drag_to": "({x}, {y}) へドラッグ",
        "hint_scroll": "{clicks} 段階スクロール",
        "hint_type_text": "テキストを入力（{count} 文字）",
        "hint_send_keys": "キーボードキーを送信",
        "hint_hold_key": "キーボードキーを押し続ける",
        "hint_release_key": "キーボードキーを離す",
        "hint_wait": "ページの応答を待機",
        "hint_activate_window": "ウィンドウをアクティブ化: {title}",
        "hint_generic": "アクションを実行: {action}",
    },
    "ru": {
        "overlay_title": "ИИ управляет этим компьютером",
        "coordinates": "Координаты ({x}, {y})",
        "click_screen": "Нажать на экран",
        "type_text": "Ввести текст",
        "character_count": "Символов: {count}",
        "capture_screen": "Захватить экран",
        "preparing_clean_capture": "Подготовка чистого снимка без оверлея",
        "screenshot_complete": "Скриншот готов",
        "screen_returned": "Изображение экрана передано ИИ",
        "recognize_text": "Распознать текст на экране",
        "ocr_processing": "OCR обрабатывает изображение",
        "recognition_complete": "Распознавание завершено",
        "text_regions_found": "Найдено текстовых областей: {count}",
        "move_mouse": "Переместить мышь",
        "press_mouse": "Нажать кнопку мыши",
        "release_mouse": "Отпустить кнопку мыши",
        "mouse_button": "{button}",
        "button_left": "левая кнопка",
        "button_right": "правая кнопка",
        "button_middle": "средняя кнопка",
        "drag_mouse": "Перетащить мышь",
        "hold_key": "Удерживать клавишу",
        "holding_key": "ИИ удерживает клавишу",
        "release_key": "Отпустить клавишу",
        "releasing_key": "ИИ отпускает клавишу",
        "send_keys": "Отправить клавиши",
        "operating_window": "ИИ управляет текущим окном",
        "wait_response": "Ожидание ответа страницы",
        "wait_milliseconds": "{milliseconds} мс",
        "activate_window": "Активировать окно",
        "execute_automation": "Выполнить автоматические действия",
        "action_count": "Действий: {count}",
        "ai_operating": "ИИ управляет компьютером",
        "hint_move_to": "Переместить мышь в ({x}, {y})",
        "hint_move_mouse": "Переместить мышь",
        "hint_curve": "Переместить мышь по пути ({count} точек)",
        "hint_click_at": "Нажать на экран ({x}, {y})",
        "hint_click_mouse": "Нажать кнопку мыши",
        "hint_double_click": "Дважды нажать кнопку мыши",
        "hint_right_click": "Нажать правой кнопкой",
        "hint_press_mouse": "Нажать кнопку мыши",
        "hint_release_mouse": "Отпустить кнопку мыши",
        "hint_drag_to": "Перетащить в ({x}, {y})",
        "hint_scroll": "Прокрутить: {clicks} шагов",
        "hint_type_text": "Ввести текст ({count} символов)",
        "hint_send_keys": "Отправить клавиши",
        "hint_hold_key": "Удерживать клавишу",
        "hint_release_key": "Отпустить клавишу",
        "hint_wait": "Ожидать ответа страницы",
        "hint_activate_window": "Активировать окно: {title}",
        "hint_generic": "Выполнить действие: {action}",
    },
    "ko": {
        "overlay_title": "AI가 이 컴퓨터를 제어하고 있습니다",
        "coordinates": "좌표 ({x}, {y})",
        "click_screen": "화면 클릭",
        "type_text": "텍스트 입력",
        "character_count": "{count}자",
        "capture_screen": "화면 캡처",
        "preparing_clean_capture": "오버레이 없이 깨끗한 캡처 준비 중",
        "screenshot_complete": "스크린샷 완료",
        "screen_returned": "화면 이미지를 AI에 반환했습니다",
        "recognize_text": "화면 텍스트 인식",
        "ocr_processing": "OCR이 화면을 처리하고 있습니다",
        "recognition_complete": "인식 완료",
        "text_regions_found": "{count}개의 텍스트 영역 발견",
        "move_mouse": "마우스 이동",
        "press_mouse": "마우스 버튼 누르기",
        "release_mouse": "마우스 버튼 놓기",
        "mouse_button": "{button}",
        "button_left": "왼쪽 버튼",
        "button_right": "오른쪽 버튼",
        "button_middle": "가운데 버튼",
        "drag_mouse": "마우스 드래그",
        "hold_key": "키보드 키 누르기",
        "holding_key": "AI가 키를 누르고 있습니다",
        "release_key": "키보드 키 놓기",
        "releasing_key": "AI가 키를 놓고 있습니다",
        "send_keys": "키보드 키 전송",
        "operating_window": "AI가 현재 창을 조작하고 있습니다",
        "wait_response": "화면 응답 대기",
        "wait_milliseconds": "{milliseconds}밀리초",
        "activate_window": "창 활성화",
        "execute_automation": "자동 작업 실행",
        "action_count": "총 {count}개 작업",
        "ai_operating": "AI가 컴퓨터를 제어하고 있습니다",
        "hint_move_to": "마우스를 ({x}, {y})로 이동",
        "hint_move_mouse": "마우스 이동",
        "hint_curve": "경로를 따라 마우스 이동({count}개 지점)",
        "hint_click_at": "화면 클릭 ({x}, {y})",
        "hint_click_mouse": "마우스 클릭",
        "hint_double_click": "마우스 더블 클릭",
        "hint_right_click": "마우스 오른쪽 클릭",
        "hint_press_mouse": "마우스 버튼 누르기",
        "hint_release_mouse": "마우스 버튼 놓기",
        "hint_drag_to": "({x}, {y})로 드래그",
        "hint_scroll": "{clicks}단계 스크롤",
        "hint_type_text": "텍스트 입력({count}자)",
        "hint_send_keys": "키보드 키 전송",
        "hint_hold_key": "키보드 키 누르기",
        "hint_release_key": "키보드 키 놓기",
        "hint_wait": "페이지 응답 대기",
        "hint_activate_window": "창 활성화: {title}",
        "hint_generic": "작업 실행: {action}",
    },
    "es": {
        "overlay_title": "La IA está controlando este equipo",
        "coordinates": "Coordenadas ({x}, {y})",
        "click_screen": "Hacer clic en la pantalla",
        "type_text": "Escribir texto",
        "character_count": "{count} caracteres",
        "capture_screen": "Capturar pantalla",
        "preparing_clean_capture": "Preparando una captura limpia sin la superposición",
        "screenshot_complete": "Captura completada",
        "screen_returned": "Imagen de pantalla devuelta a la IA",
        "recognize_text": "Reconocer texto en pantalla",
        "ocr_processing": "OCR está procesando la pantalla",
        "recognition_complete": "Reconocimiento completado",
        "text_regions_found": "Se encontraron {count} regiones de texto",
        "move_mouse": "Mover el ratón",
        "press_mouse": "Pulsar botón del ratón",
        "release_mouse": "Soltar botón del ratón",
        "mouse_button": "{button}",
        "button_left": "botón izquierdo",
        "button_right": "botón derecho",
        "button_middle": "botón central",
        "drag_mouse": "Arrastrar el ratón",
        "hold_key": "Mantener pulsada una tecla",
        "holding_key": "La IA mantiene pulsada la tecla",
        "release_key": "Soltar una tecla",
        "releasing_key": "La IA está soltando la tecla",
        "send_keys": "Enviar teclas",
        "operating_window": "La IA está operando la ventana actual",
        "wait_response": "Esperar la respuesta de la página",
        "wait_milliseconds": "{milliseconds} ms",
        "activate_window": "Activar ventana",
        "execute_automation": "Ejecutar acciones automáticas",
        "action_count": "{count} acciones",
        "ai_operating": "La IA está operando el equipo",
        "hint_move_to": "Mover el ratón a ({x}, {y})",
        "hint_move_mouse": "Mover el ratón",
        "hint_curve": "Mover el ratón por una ruta ({count} puntos)",
        "hint_click_at": "Hacer clic en la pantalla ({x}, {y})",
        "hint_click_mouse": "Hacer clic con el ratón",
        "hint_double_click": "Hacer doble clic",
        "hint_right_click": "Hacer clic con el botón derecho",
        "hint_press_mouse": "Pulsar botón del ratón",
        "hint_release_mouse": "Soltar botón del ratón",
        "hint_drag_to": "Arrastrar a ({x}, {y})",
        "hint_scroll": "Desplazar {clicks} pasos",
        "hint_type_text": "Escribir texto ({count} caracteres)",
        "hint_send_keys": "Enviar teclas",
        "hint_hold_key": "Mantener pulsada una tecla",
        "hint_release_key": "Soltar una tecla",
        "hint_wait": "Esperar la respuesta de la página",
        "hint_activate_window": "Activar ventana: {title}",
        "hint_generic": "Ejecutar acción: {action}",
    },
    "fr": {
        "overlay_title": "L’IA contrôle cet ordinateur",
        "coordinates": "Coordonnées ({x}, {y})",
        "click_screen": "Cliquer sur l’écran",
        "type_text": "Saisir du texte",
        "character_count": "{count} caractères",
        "capture_screen": "Capturer l’écran",
        "preparing_clean_capture": "Préparation d’une capture propre sans la surcouche",
        "screenshot_complete": "Capture terminée",
        "screen_returned": "Image de l’écran renvoyée à l’IA",
        "recognize_text": "Reconnaître le texte à l’écran",
        "ocr_processing": "L’OCR traite l’écran",
        "recognition_complete": "Reconnaissance terminée",
        "text_regions_found": "{count} zones de texte détectées",
        "move_mouse": "Déplacer la souris",
        "press_mouse": "Appuyer sur un bouton de la souris",
        "release_mouse": "Relâcher le bouton de la souris",
        "mouse_button": "{button}",
        "button_left": "bouton gauche",
        "button_right": "bouton droit",
        "button_middle": "bouton central",
        "drag_mouse": "Faire glisser la souris",
        "hold_key": "Maintenir une touche",
        "holding_key": "L’IA maintient la touche",
        "release_key": "Relâcher une touche",
        "releasing_key": "L’IA relâche la touche",
        "send_keys": "Envoyer des touches",
        "operating_window": "L’IA utilise la fenêtre active",
        "wait_response": "Attendre la réponse de la page",
        "wait_milliseconds": "{milliseconds} ms",
        "activate_window": "Activer la fenêtre",
        "execute_automation": "Exécuter des actions automatiques",
        "action_count": "{count} actions",
        "ai_operating": "L’IA contrôle l’ordinateur",
        "hint_move_to": "Déplacer la souris vers ({x}, {y})",
        "hint_move_mouse": "Déplacer la souris",
        "hint_curve": "Déplacer la souris le long d’un trajet ({count} points)",
        "hint_click_at": "Cliquer sur l’écran ({x}, {y})",
        "hint_click_mouse": "Cliquer avec la souris",
        "hint_double_click": "Double-cliquer avec la souris",
        "hint_right_click": "Cliquer avec le bouton droit",
        "hint_press_mouse": "Appuyer sur un bouton de la souris",
        "hint_release_mouse": "Relâcher le bouton de la souris",
        "hint_drag_to": "Faire glisser vers ({x}, {y})",
        "hint_scroll": "Faire défiler de {clicks} crans",
        "hint_type_text": "Saisir du texte ({count} caractères)",
        "hint_send_keys": "Envoyer des touches",
        "hint_hold_key": "Maintenir une touche",
        "hint_release_key": "Relâcher une touche",
        "hint_wait": "Attendre la réponse de la page",
        "hint_activate_window": "Activer la fenêtre : {title}",
        "hint_generic": "Exécuter l’action : {action}",
    },
    "de": {
        "overlay_title": "Die KI steuert diesen Computer",
        "coordinates": "Koordinaten ({x}, {y})",
        "click_screen": "Auf Bildschirm klicken",
        "type_text": "Text eingeben",
        "character_count": "{count} Zeichen",
        "capture_screen": "Bildschirm erfassen",
        "preparing_clean_capture": "Saubere Aufnahme ohne Overlay wird vorbereitet",
        "screenshot_complete": "Screenshot abgeschlossen",
        "screen_returned": "Bildschirmbild an die KI zurückgegeben",
        "recognize_text": "Bildschirmtext erkennen",
        "ocr_processing": "OCR verarbeitet den Bildschirm",
        "recognition_complete": "Erkennung abgeschlossen",
        "text_regions_found": "{count} Textbereiche gefunden",
        "move_mouse": "Maus bewegen",
        "press_mouse": "Maustaste drücken",
        "release_mouse": "Maustaste loslassen",
        "mouse_button": "{button}",
        "button_left": "linke Taste",
        "button_right": "rechte Taste",
        "button_middle": "mittlere Taste",
        "drag_mouse": "Maus ziehen",
        "hold_key": "Taste gedrückt halten",
        "holding_key": "Die KI hält die Taste gedrückt",
        "release_key": "Taste loslassen",
        "releasing_key": "Die KI lässt die Taste los",
        "send_keys": "Tasten senden",
        "operating_window": "Die KI bedient das aktuelle Fenster",
        "wait_response": "Auf Seitenantwort warten",
        "wait_milliseconds": "{milliseconds} ms",
        "activate_window": "Fenster aktivieren",
        "execute_automation": "Automatische Aktionen ausführen",
        "action_count": "{count} Aktionen",
        "ai_operating": "Die KI bedient den Computer",
        "hint_move_to": "Maus nach ({x}, {y}) bewegen",
        "hint_move_mouse": "Maus bewegen",
        "hint_curve": "Maus entlang eines Pfads bewegen ({count} Punkte)",
        "hint_click_at": "Auf Bildschirm klicken ({x}, {y})",
        "hint_click_mouse": "Mit der Maus klicken",
        "hint_double_click": "Doppelklick ausführen",
        "hint_right_click": "Rechtsklick ausführen",
        "hint_press_mouse": "Maustaste drücken",
        "hint_release_mouse": "Maustaste loslassen",
        "hint_drag_to": "Nach ({x}, {y}) ziehen",
        "hint_scroll": "{clicks} Schritte scrollen",
        "hint_type_text": "Text eingeben ({count} Zeichen)",
        "hint_send_keys": "Tasten senden",
        "hint_hold_key": "Taste gedrückt halten",
        "hint_release_key": "Taste loslassen",
        "hint_wait": "Auf Seitenantwort warten",
        "hint_activate_window": "Fenster aktivieren: {title}",
        "hint_generic": "Aktion ausführen: {action}",
    },
}


def _locale_language(locale_text: str) -> Optional[str]:
    """Map a locale string returned by Windows/POSIX to a preset language."""
    normalized = locale_text.strip().lower().replace("_", "-")
    patterns = (
        ("zh", ("zh-", "chinese")),
        ("ja", ("ja-", "japanese")),
        ("ru", ("ru-", "russian")),
        ("ko", ("ko-", "korean")),
        ("es", ("es-", "spanish")),
        ("fr", ("fr-", "french")),
        ("de", ("de-", "german")),
        ("en", ("en-", "english")),
    )
    for language, markers in patterns:
        if any(marker in normalized for marker in markers):
            return language
    return None


def _detect_ui_language() -> str:
    """Detect the operating-system language once and default to English."""
    candidates = []
    try:
        candidates.append(locale.getlocale())
    except Exception:
        pass
    try:
        candidates.append(locale.getlocale(locale.LC_CTYPE))
    except Exception:
        pass
    try:
        get_default_locale = getattr(locale, "getdefaultlocale", None)
        if get_default_locale is not None:
            candidates.append(get_default_locale())
    except Exception:
        pass

    for candidate in candidates:
        try:
            locale_text = " ".join(str(value) for value in candidate if value)
        except (TypeError, ValueError):
            locale_text = str(candidate or "")
        language = _locale_language(locale_text)
        if language in _SUPPORTED_LANGUAGES:
            return language
    return "en"


def get_ui_language() -> str:
    """Return the cached operating-system language for overlay prompts."""
    global _ui_language
    if _ui_language is None:
        with _language_lock:
            if _ui_language is None:
                _ui_language = _detect_ui_language()
    return _ui_language


def tr(key: str, **values: object) -> str:
    """Translate an overlay prompt, falling back to English."""
    language = get_ui_language()
    template = _TRANSLATIONS.get(language, {}).get(key)
    if template is None:
        template = _TRANSLATIONS["en"].get(key, key)
    try:
        return template.format(**values)
    except (KeyError, ValueError):
        return template


def _overlay_enabled() -> bool:
    """Return whether the platform and configuration support the overlay."""
    if sys.platform != "win32":
        return False
    setting = os.getenv(_ENABLE_ENV, "1").strip().lower()
    return setting not in {"0", "false", "off", "no"}


def _safe_label(value: str, limit: int = 96) -> str:
    """Keep overlay text on a single line and reasonably short."""
    compact = re.sub(r"\s+", " ", str(value)).strip()
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1] + "…"


def _log_overlay_error(message: str) -> None:
    """Log without writing to stdout, which is reserved for MCP JSON-RPC."""
    try:
        print(f"[COMPUTER_CONTROL_MCP overlay] {message}", file=sys.stderr)
    except Exception:
        pass


@dataclass(frozen=True)
class _ShowCommand:
    token: int
    action: str
    detail: str


@dataclass(frozen=True)
class _HideCommand:
    token: Optional[int]
    delay: float
    done: Optional[threading.Event] = None


@dataclass(frozen=True)
class _StopCommand:
    done: threading.Event


class _OverlayWindow(threading.Thread):
    """Own a Tk event loop in a daemon thread."""

    def __init__(self) -> None:
        super().__init__(name="computer-control-overlay", daemon=True)
        self.commands: queue.Queue[object] = queue.Queue()
        self.ready = threading.Event()
        self.failed = False
        self.root = None
        self.window = None
        self.hwnd = None
        self.canvas = None
        self.title_label = None
        self.action_label = None
        self.detail_label = None
        self._current_token: Optional[int] = None
        self._hide_after_id = None

    def run(self) -> None:
        try:
            self._attach_to_default_desktop()
            self._create_window()
        except Exception as exc:
            self.failed = True
            _log_overlay_error(f"could not create activity overlay: {exc}")
            self.ready.set()
            return

        self.ready.set()
        try:
            self.root.after(20, self._drain_commands)
            self.root.mainloop()
        except Exception as exc:
            self.failed = True
            _log_overlay_error(f"overlay event loop stopped: {exc}")

    @staticmethod
    def _attach_to_default_desktop() -> None:
        """Create the overlay on the interactive Windows desktop when possible."""
        try:
            user32 = ctypes.windll.user32
            desktop = user32.OpenDesktopW("Default", 0, False, 0x01FF)
            if desktop:
                try:
                    user32.SetThreadDesktop(desktop)
                finally:
                    user32.CloseDesktop(desktop)
        except Exception:
            # The normal process desktop is still a valid fallback.
            pass

    def _create_window(self) -> None:
        import tkinter as tk

        user32 = ctypes.windll.user32
        left = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
        top = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
        width = user32.GetSystemMetrics(78)  # SM_CXVIRTUALSCREEN
        height = user32.GetSystemMetrics(79)  # SM_CYVIRTUALSCREEN
        if width <= 0 or height <= 0:
            raise RuntimeError("Windows returned invalid virtual-screen dimensions")

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Computer Control MCP Activity")

        self.window = tk.Toplevel(self.root)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.configure(bg=_TRANSPARENT_COLOR)
        self.window.geometry(f"{width}x{height}{left:+d}{top:+d}")
        self.window.attributes("-topmost", True)
        self.window.attributes("-transparentcolor", _TRANSPARENT_COLOR)

        self.canvas = tk.Canvas(
            self.window,
            bg=_TRANSPARENT_COLOR,
            highlightthickness=0,
            borderwidth=0,
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.create_rectangle(
            3,
            3,
            width - 3,
            height - 3,
            outline=_GREEN,
            width=6,
        )

        card = tk.Frame(
            self.window,
            bg=_PANEL_BG,
            highlightbackground=_GREEN,
            highlightcolor=_GREEN,
            highlightthickness=2,
            padx=16,
            pady=10,
        )
        card.place(relx=1.0, rely=1.0, x=-22, y=-22, anchor="se")

        brand_font = ("Consolas", 8, "bold")
        language_fonts = {
            "zh": "Microsoft YaHei UI",
            "ja": "Yu Gothic UI",
            "ko": "Malgun Gothic",
        }
        ui_font = language_fonts.get(get_ui_language(), "Segoe UI")
        action_font = (ui_font, 12, "bold")
        detail_font = (ui_font, 9)

        tk.Label(
            card,
            text="COMPUTER CONTROL MCP",
            bg=_PANEL_BG,
            fg=_GREEN,
            font=brand_font,
            anchor="w",
        ).pack(fill="x")
        self.title_label = tk.Label(
            card,
            text=os.getenv(_TEXT_ENV) or tr("overlay_title"),
            bg=_PANEL_BG,
            fg=_TEXT,
            font=action_font,
            anchor="w",
        )
        self.title_label.pack(fill="x", pady=(2, 0))
        self.action_label = tk.Label(
            card,
            text="",
            bg=_PANEL_BG,
            fg=_MUTED_TEXT,
            font=detail_font,
            anchor="w",
            justify="left",
        )
        self.action_label.pack(fill="x", pady=(3, 0))
        self.detail_label = tk.Label(
            card,
            text="",
            bg=_PANEL_BG,
            fg="#94A3B8",
            font=detail_font,
            anchor="w",
            justify="left",
        )
        self.detail_label.pack(fill="x")

        self.window.update_idletasks()
        child_hwnd = self.window.winfo_id()
        self.hwnd = user32.GetParent(child_hwnd) or child_hwnd
        self._make_click_through()

    def _make_click_through(self) -> None:
        """Apply Windows extended styles so the overlay cannot intercept input."""
        user32 = ctypes.windll.user32
        hwnd = self.hwnd or self.window.winfo_id()
        gwl_exstyle = -20
        ws_ex_layered = 0x00080000
        ws_ex_transparent = 0x00000020
        ws_ex_toolwindow = 0x00000080
        ws_ex_noactivate = 0x08000000

        get_style = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_style = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        get_style.argtypes = [ctypes.c_void_p, ctypes.c_int]
        get_style.restype = ctypes.c_longlong
        set_style.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_longlong]
        set_style.restype = ctypes.c_longlong
        style = get_style(hwnd, gwl_exstyle)
        style |= (
            ws_ex_layered
            | ws_ex_transparent
            | ws_ex_toolwindow
            | ws_ex_noactivate
        )
        set_style(hwnd, gwl_exstyle, style)

    def _show(self, command: _ShowCommand) -> None:
        self._cancel_scheduled_hide()
        self._current_token = command.token
        self.action_label.configure(text=_safe_label(command.action))
        self.detail_label.configure(text=_safe_label(command.detail))

        if not self.window.winfo_viewable():
            self.window.deiconify()
        self.window.lift()
        self.window.attributes("-topmost", True)
        hwnd_topmost = -1
        swp_nomove = 0x0002
        swp_nosize = 0x0001
        swp_noactivate = 0x0010
        swp_showwindow = 0x0040
        user32 = ctypes.windll.user32
        user32.SetWindowPos.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.SetWindowPos.restype = ctypes.c_bool
        user32.SetWindowPos(
            self.hwnd or self.window.winfo_id(),
            ctypes.c_void_p(hwnd_topmost),
            0,
            0,
            0,
            0,
            swp_nomove | swp_nosize | swp_noactivate | swp_showwindow,
        )

    def _hide(self, command: _HideCommand) -> None:
        if command.token is not None and command.token != self._current_token:
            if command.done is not None:
                command.done.set()
            return

        if command.delay > 0:
            token = self._current_token
            self._hide_after_id = self.root.after(
                max(1, int(command.delay * 1000)),
                lambda: self._finish_delayed_hide(token, command.done),
            )
            return

        self._hide_now()
        if command.done is not None:
            command.done.set()

    def _finish_delayed_hide(
        self, token: Optional[int], done: Optional[threading.Event]
    ) -> None:
        self._hide_after_id = None
        if token == self._current_token:
            self._hide_now()
        if done is not None:
            done.set()

    def _hide_now(self) -> None:
        self._cancel_scheduled_hide()
        self._current_token = None
        if self.window is not None:
            self.window.withdraw()

    def _cancel_scheduled_hide(self) -> None:
        if self._hide_after_id is not None:
            try:
                self.root.after_cancel(self._hide_after_id)
            except Exception:
                pass
            self._hide_after_id = None

    def _drain_commands(self) -> None:
        stopping = False
        try:
            for _ in range(100):
                try:
                    command = self.commands.get_nowait()
                except queue.Empty:
                    break

                if isinstance(command, _ShowCommand):
                    self._show(command)
                elif isinstance(command, _HideCommand):
                    self._hide(command)
                elif isinstance(command, _StopCommand):
                    self._hide_now()
                    command.done.set()
                    self.root.quit()
                    stopping = True
                    return
        finally:
            if self.window is not None and not stopping:
                self.root.after(20, self._drain_commands)


class AIActivity:
    """Mutable handle for one visible computer-control activity."""

    def __init__(self, action: str, detail: str = "") -> None:
        self._enabled = _overlay_enabled()
        self._started_at = time.monotonic()
        self._finished = False
        self.token: Optional[int] = None
        if self._enabled:
            self.token = _request_show(action, detail)

    def update(self, action: str, detail: str = "") -> None:
        if self._finished or not self._enabled:
            return
        self.token = _request_show(action, detail)

    def finish(self, min_visible: float = 0.55) -> None:
        if self._finished:
            return
        self._finished = True
        if not self._enabled:
            return
        elapsed = time.monotonic() - self._started_at
        delay = max(0.0, float(min_visible) - elapsed)
        _request_hide(self.token, delay)


_overlay_thread: Optional[_OverlayWindow] = None
_overlay_lock = threading.Lock()
_next_token = 0


def _get_or_start_overlay() -> Optional[_OverlayWindow]:
    global _overlay_thread
    if not _overlay_enabled():
        return None

    with _overlay_lock:
        if _overlay_thread is None:
            _overlay_thread = _OverlayWindow()
            _overlay_thread.start()

        overlay = _overlay_thread

    overlay.ready.wait(timeout=1.5)
    if overlay.failed:
        return None
    return overlay


def _new_token() -> int:
    global _next_token
    with _overlay_lock:
        _next_token += 1
        return _next_token


def _request_show(action: str, detail: str = "") -> Optional[int]:
    overlay = _get_or_start_overlay()
    if overlay is None:
        return None
    token = _new_token()
    overlay.commands.put(_ShowCommand(token, action, detail))
    return token


def _request_hide(token: Optional[int], delay: float = 0.0) -> None:
    overlay = _overlay_thread
    if overlay is None or overlay.failed:
        return
    overlay.commands.put(_HideCommand(token, max(0.0, delay)))


def begin_ai_activity(action: str, detail: str = "") -> AIActivity:
    """Show that the AI is controlling the computer and return a handle."""
    try:
        return AIActivity(action, detail)
    except Exception as exc:
        _log_overlay_error(f"activity overlay unavailable: {exc}")
        activity = AIActivity.__new__(AIActivity)
        activity._enabled = False
        activity._started_at = time.monotonic()
        activity._finished = False
        activity.token = None
        return activity


@contextmanager
def ai_activity(
    action: str, detail: str = "", min_visible: float = 0.55
) -> Iterator[AIActivity]:
    """Context manager that hides the activity indicator afterwards."""
    activity = begin_ai_activity(action, detail)
    try:
        yield activity
    finally:
        activity.finish(min_visible=min_visible)


def hide_overlay(wait: bool = False, timeout: float = 0.35) -> None:
    """Hide immediately, optionally waiting until the window is withdrawn."""
    overlay = _overlay_thread
    if overlay is None or overlay.failed:
        return

    done = threading.Event() if wait else None
    overlay.commands.put(_HideCommand(None, 0.0, done))
    if done is not None:
        done.wait(timeout=max(0.0, timeout))


def prepare_for_screenshot() -> None:
    """Keep the clean capture path explicit and easy to discover."""
    hide_overlay(wait=True)


def shutdown_overlay() -> None:
    """Stop the overlay thread during normal server shutdown."""
    global _overlay_thread
    with _overlay_lock:
        overlay = _overlay_thread
        _overlay_thread = None
    if overlay is None or overlay.failed:
        return

    done = threading.Event()
    overlay.commands.put(_StopCommand(done))
    done.wait(timeout=0.7)


atexit.register(shutdown_overlay)
