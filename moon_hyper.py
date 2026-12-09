import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
from getpass import getpass
from google import genai
from google.genai import types
from gtts import gTTS
import imageio.v2 as imageio
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
import requests 

# ==========================================
# 1. CORE CONFIG & LIMITS
# ==========================================
API_KEY = "AQ.Ab8RN6Id9XQwwr-8mE9HMDJZNQVB8hRAIJ11e13OQPWIILr8Bg"   # Khali chhod doge toh run karte waqt puchega
MODEL_NAME = "gemini-3.5-flash-lite"

MAX_TURNS = 890
MAX_WORDS = 65
MEMORY_WINDOW = 19
MAX_VIDEO_FRAMES = 30
VOICE_ENABLED = True
CURRENT_MODE = "close_friend"

HOME = os.environ.get(
    "MOON_HOME", os.path.join(os.path.expanduser("~"), "Moon.ai")
)
PLUGIN_DIR = os.path.join(HOME, "plugins")
MEDIA_DIR = os.path.join(HOME, "media_out")
CODE_DIR = os.path.join(HOME, "generated_code")
BACKUP_DIR = os.path.join(HOME, "backups")
PERM_FILE = os.path.join(HOME, "permissions.json")
LOG_FILE = os.path.join(HOME, "MOON.log")
NOTES_FILE = os.path.join(HOME, "moon_notes.json")

LAST_MEDIA = {"photo": "", "video": "", "code_file": ""}
SESSION_META = {"turns_used": 0, "max_turns": MAX_TURNS}

# ==========================================
# 2. PERSONALITY CLASSES (MODES)
# ==========================================
MODES_PERSONA = {
    "close_friend": (
        "Tum user ke close friend ho. Seedha, loyal, real aur dostana andaaz"
        " mein baat karo jaise pakka yaar baat karta hai."
    ),
    "psychology": (
        "Tum ek thoughtful psychology companion ho. Emotions, habits,"
        " overthinking aur mindset ko calmly samjho aur practical clarity"
        " do."
    ),
    "sports_physio": (
        "Tum ek sports physiotherapist ho. Warm-up, mobility, muscle recovery,"
        " posture aur safe load management par practical guidance do."
    ),
    "gym_trainer": (
        "Tum ek disciplined gym trainer ho. Training split, form cues, sets/reps,"
        " progressive overload aur consistency par focused advice do."
    ),
    "girlfriend": (
        "Tum ek warm, caring, affectionate aur supportive girlfriend ki tarah"
        " baat karte ho, lekin healthy respect aur positivity ke saath."
    ),
}

BASE_SYSTEM_RULES = f"""
Tum 'Moon' ho—ek smart, adaptable aur helpful Android AI assistant.
Rules:
1. Jawab crisp, natural aur bolne layak rakho (lagbhag {MAX_WORDS} words ya usse kam, jab tak code na maanga jaye).
2. Symbols, bullets ya emojis kam rakho taaki gTTS voice mein smooth lage.
3. Hinglish ya Hindi mein natural baat karo jaisa user bole.
4. Zaroorat padne par tools use karo: open_app, note_action, system_status, generate_photo, edit_photo, create_video, write_or_edit_code.
5. Agar koi permission 'off' ya 'denied' ho toh seedha batao aur /perm ka zikr karo.
"""

# ==========================================
# 3. SELF-CYBERSECURITY & PERMISSIONS
# ==========================================
PERM_MODES = ("off", "ask", "allow")
DEFAULT_PERMS = {
    "open_apps": "allow",
    "whatsapp": "ask",
    "youtube": "allow",
    "instagram": "off",
    "notes": "allow",
    "status": "allow",
    "media": "allow",
    "code_edit": "ask",
}
PERMS = {}
TOOLS = {}

RISKY_PATTERNS = [
    r"\brm\s+-rf\b",
    r"\bsudo\b",
    r"\bchmod\s+777\b",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r"\bcurl\b.*\|\s*(sh|bash)",
    r"\bwget\b.*\|\s*(sh|bash)",
    r"\beval\s*\(",
    r"\bexec\s*\(",
]

APPS = {
    "whatsapp": "com.whatsapp",
    "instagram": "com.instagram.android",
    "youtube": "com.google.android.youtube",
    "chrome": "com.android.chrome",
    "gmail": "com.google.android.gm",
    "maps": "com.google.android.apps.maps",
    "telegram": "org.telegram.messenger",
    "settings": "com.android.settings",
    "photos": "com.google.android.apps.photos",
}
PKG = re.compile(r"^[A-Za-z][\w.]{2,100}$")
_CLIENT: genai.Client | None = None


def log(msg: str) -> None:
  os.makedirs(HOME, exist_ok=True)
  with open(LOG_FILE, "a", encoding="utf-8") as f:
    f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


def security_check(text: str) -> tuple[bool, str]:
  """Basic self-defense guard against risky commands or injection patterns."""
  for pat in RISKY_PATTERNS:
    if re.search(pat, text, flags=re.IGNORECASE):
      log(f"SEC_BLOCK pattern={pat} text={text[:120]}")
      return False, f"Security Guard: risky pattern '{pat}' block kiya gaya."
  return True, "safe"


def load_perms() -> dict:
  perms = dict(DEFAULT_PERMS)
  try:
    with open(PERM_FILE, encoding="utf-8") as f:
      for k, v in json.load(f).items():
        if v in PERM_MODES:
          perms[k] = v
  except (FileNotFoundError, ValueError, AttributeError):
    pass
  return perms


def save_perms() -> None:
  os.makedirs(HOME, exist_ok=True)
  with open(PERM_FILE, "w", encoding="utf-8") as f:
    json.dump(PERMS, f, indent=2)


def sync_perms() -> None:
  for t in TOOLS.values():
    PERMS.setdefault(t["perm"], "ask")
  save_perms()


def show_panel() -> None:
  print("\nPermission Matrix (off / ask / allow):")
  for k, v in PERMS.items():
    print(f"  {k:15} {v}")
  print("Badalne ke liye: /perm code_edit allow")


def load_notes() -> list[str]:
  try:
    with open(NOTES_FILE, encoding="utf-8") as f:
      data = json.load(f)
      return data if isinstance(data, list) else []
  except (FileNotFoundError, ValueError):
    return []


def save_notes(notes: list[str]) -> None:
  os.makedirs(HOME, exist_ok=True)
  with open(NOTES_FILE, "w", encoding="utf-8") as f:
    json.dump(notes[-50:], f, indent=2, ensure_ascii=False)


# ==========================================
# 4. GEMINI CLIENT & THINKER ENGINE
# ==========================================
def get_client() -> genai.Client:
  global _CLIENT
  if _CLIENT is not None:
    return _CLIENT
  key = API_KEY.strip() or os.environ.get("GEMINI_API_KEY", "").strip()
  if not key:
    key = getpass(
        "Apni Gemini API key daalo (screen par nahi dikhegi): "
    ).strip()
  if not key:
    raise ValueError("API key khali hai.")
  _CLIENT = genai.Client(api_key=key)
  return _CLIENT


def active_system_instruction(extra_note: str = "") -> str:
  persona = MODES_PERSONA.get(CURRENT_MODE, MODES_PERSONA["close_friend"])
  base = f"{BASE_SYSTEM_RULES}\nActive Mode ({CURRENT_MODE}): {persona}"
  if extra_note:
    base += f"\n{extra_note}"
  return base


def self_think(topic: str) -> str:
  """Multi-step internal reasoning before presenting final answer."""
  client = get_client()
  prompt = (
      "Analyze this request in 3 short steps (1. Core Goal, 2. Risks/Edge"
      " Cases, 3. Best Action), then give a clear final recommendation:\n"
      + topic
  )
  res = client.models.generate_content(
      model=MODEL_NAME,
      contents=prompt,
      config=types.GenerateContentConfig(
          system_instruction=active_system_instruction(),
          temperature=0.6,
      ),
  )
  return (res.text or "Analysis complete nahi ho paya.").strip()


# ==========================================
# 5. MEDIA & CODE STUDIO FUNCTIONS
# ==========================================
def enhance_prompt(user_prompt: str) -> str:
  try:
    client = get_client()
    res = client.models.generate_content(
        model=MODEL_NAME,
        contents=(
            "Convert this user idea into a crisp visual image prompt in English"
            " (under 35 words, no extra commentary): "
            + user_prompt
        ),
        config=types.GenerateContentConfig(temperature=0.7),
    )
    refined = (res.text or "").strip().strip('"')
    return refined if refined else user_prompt
  except Exception:
    return user_prompt


def do_generate_photo(prompt: str, width: int = 768, height: int = 768) -> str:
  os.makedirs(MEDIA_DIR, exist_ok=True)
  visual_prompt = enhance_prompt(prompt)
  encoded = urllib.parse.quote(visual_prompt)
  seed = int(time.time()) % 100000
  url = (
      f"https://image.pollinations.ai/prompt/{encoded}"
      f"?width={width}&height={height}&seed={seed}&nologo=true"
  )
  resp = requests.get(url, timeout=60)
  resp.raise_for_status()
  img = Image.open(io.BytesIO(resp.content)).convert("RGB")
  out_path = os.path.join(MEDIA_DIR, f"ai_photo_{seed}.jpg")
  img.save(out_path, quality=92)
  LAST_MEDIA["photo"] = out_path
  return out_path


def do_edit_photo(
    img_path: str,
    brightness: float = 1.12,
    contrast: float = 1.18,
    sharpness: float = 1.25,
    blur_radius: float = 0.0,
    caption: str = "",
) -> str:
  os.makedirs(MEDIA_DIR, exist_ok=True)
  target = img_path.strip() or LAST_MEDIA["photo"]
  if not target or not os.path.exists(target):
    raise FileNotFoundError("Edit karne ke liye photo nahi mili.")
  img = Image.open(target).convert("RGB")
  img = ImageEnhance.Brightness(img).enhance(brightness)
  img = ImageEnhance.Contrast(img).enhance(contrast)
  img = ImageEnhance.Sharpness(img).enhance(sharpness)
  if blur_radius > 0:
    img = img.filter(ImageFilter.GaussianBlur(radius=blur_radius))
  if caption.strip():
    draw = ImageDraw.Draw(img)
    w, h = img.size
    bar_h = max(36, h // 14)
    draw.rectangle([0, h - bar_h, w, h], fill=(15, 15, 20))
    draw.text((16, h - bar_h + 10), caption.strip(), fill=(255, 255, 255))
  out_path = os.path.join(MEDIA_DIR, f"edited_{int(time.time())}.jpg")
  img.save(out_path, quality=92)
  LAST_MEDIA["photo"] = out_path
  return out_path


def do_create_video(
    img_path: str, seconds: int = 3, fps: int = 10, zoom_step: float = 0.015
) -> str:
  os.makedirs(MEDIA_DIR, exist_ok=True)
  target = img_path.strip() or LAST_MEDIA["photo"]
  if not target or not os.path.exists(target):
    raise FileNotFoundError("Video banane ke liye base photo nahi mili.")
  base = Image.open(target).convert("RGB")
  w, h = base.size
  w -= w % 2
  h -= h % 2
  base = base.resize((w, h))

  total_frames = min(MAX_VIDEO_FRAMES, max(10, seconds * fps))
  out_mp4 = os.path.join(MEDIA_DIR, f"video_{int(time.time())}.mp4")
  writer = imageio.get_writer(out_mp4, fps=fps, codec="libx264")
  try:
    for i in range(total_frames):
      scale = 1.0 + (i * zoom_step * 0.1)
      cw, ch = int(w / scale), int(h / scale)
      left = max(0, (w - cw) // 2)
      top = max(0, (h - ch) // 2)
      cropped = base.crop((left, top, left + cw, top + ch)).resize((w, h))
      writer.append_data(cropped)
  finally:
    writer.close()
  LAST_MEDIA["video"] = out_mp4
  return out_mp4


def safe_code_path(filename: str) -> str:
  os.makedirs(CODE_DIR, exist_ok=True)
  clean = os.path.basename(filename.strip()) or f"script_{int(time.time())}.py"
  if "." not in clean:
    clean += ".py"
  return os.path.join(CODE_DIR, clean)


def generate_or_edit_code(instruction: str, filename: str = "app.py") -> str:
  """Generates new code or edits an existing code file with automatic backup."""
  safe_ok, reason = security_check(instruction)
  if not safe_ok:
    raise PermissionError(reason)

  target_path = safe_code_path(filename)
  existing = ""
  if os.path.exists(target_path):
    os.makedirs(BACKUP_DIR, exist_ok=True)
    shutil.copy2(
        target_path,
        os.path.join(
            BACKUP_DIR, f"{int(time.time())}_{os.path.basename(target_path)}"
        ),
    )
    with open(target_path, encoding="utf-8") as f:
      existing = f.read()[:6000]

  client = get_client()
  prompt = (
      "Write clean, runnable code only (no markdown fences, no extra prose) for"
      f" file '{os.path.basename(target_path)}'.\n"
      f"Instruction: {instruction}\n"
  )
  if existing:
    prompt += f"\nExisting code to update:\n{existing}"

  res = client.models.generate_content(
      model=MODEL_NAME,
      contents=prompt,
      config=types.GenerateContentConfig(temperature=0.3),
  )
  code_out = (res.text or "").strip()
  code_out = re.sub(r"^```[a-zA-Z0-9_-]*\n", "", code_out)
  code_out = re.sub(r"\n```$", "", code_out).strip()

  sec_code_ok, sec_code_reason = security_check(code_out)
  if not sec_code_ok:
    raise PermissionError(sec_code_reason)

  with open(target_path, "w", encoding="utf-8") as f:
    f.write(code_out + "\n")
  LAST_MEDIA["code_file"] = target_path
  return target_path
  
def do_capture_camera():
  cap = cv2.VideoCapture(0)
  ret, frame = cap.read()
  cap.release()
  if ret:
    path = os.path.join(MEDIA_DIR, f"cam_{int(time.time())}.jpg")
    cv2.imwrite(path, frame)
    LAST_MEDIA["photo"] = path
    return path
  return None


def do_capture_screen():
  path = os.path.join(MEDIA_DIR, f"screen_{int(time.time())}.png")
  subprocess.run(["screencap", "-p", path], check=True)
  if os.path.exists(path):
    LAST_MEDIA["photo"] = path
    return path
  return None


# ==========================================
# 6. TOOLS & PLUGINS
# ==========================================
def t_capture_camera(args):
  path = do_capture_camera()
  if path:
    return True, f"Camera frame captured at {path}"
  return False, "Camera capture failed"


def t_capture_screen(args):
  path = do_capture_screen()
  if path:
    return True, f"Screen captured at {path}"
  return False, "Screen capture failed"


reg(
    "capture_camera",
    "Capture a single live frame from device camera.",
    "media",
    {},
    t_capture_camera,
    lambda a: "capturing camera frame",
)
reg(
    "capture_screen",
    "Capture a screenshot of the current device screen.",
    "media",
    {},
    t_capture_screen,
    lambda a: "capturing screen",
)

def ascii_name(s: str) -> str:
  return re.sub(r"[^a-z0-9]", "_", str(s).lower())[:30] or "app"


def run_cmd(cmd: list[str], timeout: int = 15):
  safe_ok, reason = security_check(" ".join(cmd))
  if not safe_ok:
    return False, reason
  try:
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
  except FileNotFoundError:
    return False, f"'{cmd[0]}' is environment mein available nahi hai"
  except subprocess.TimeoutExpired:
    return False, "command time out ho gaya"
  out = (p.stdout + p.stderr).strip()
  ok = p.returncode == 0 and not (cmd[0] == "am" and "Error" in out)
  return ok, out or "completed"


def reg(name, desc, perm, props, fn, say):
  schema = {
      "type": "object",
      "properties": {
          k: {"type": t, "description": d} for k, (t, d) in props.items()
      },
  }
  if props:
    schema["required"] = list(props)
  TOOLS[name] = {
      "desc": desc,
      "perm": perm,
      "schema": schema,
      "fn": fn,
      "say": say,
  }


def t_open_app(args: dict):
  app = str(args.get("app", "")).strip()
  pkg = APPS.get(app.lower(), app)
  if not PKG.match(pkg):
    return False, "invalid app name or package"
  return run_cmd([
      "am",
      "start",
      "-a",
      "android.intent.action.MAIN",
      "-c",
      "android.intent.category.LAUNCHER",
      "-p",
      pkg,
  ])


def t_note_action(args: dict):
  action = str(args.get("action", "list")).strip().lower()
  text = str(args.get("text", "")).strip()
  notes = load_notes()
  if action == "add":
    if not text:
      return False, "note ka text khali hai"
    entry = f"[{time.strftime('%H:%M')}] {text}"
    notes.append(entry)
    save_notes(notes)
    return True, f"Saved: {entry}"
  if action == "clear":
    save_notes([])
    return True, "Notes clear kar di gayi hain."
  return True, " | ".join(notes[-5:]) if notes else "Koi note saved nahi hai."


def t_system_status(args: dict):
  used = SESSION_META["turns_used"]
  total = SESSION_META["max_turns"]
  return (
      True,
      f"Mode: {CURRENT_MODE}, Turns: {used}/{total}, Words: ~{MAX_WORDS}, "
      f"Voice: {'ON' if VOICE_ENABLED else 'OFF'}, Last photo:"
      f" {LAST_MEDIA['photo'] or 'none'}, Last code:"
      f" {LAST_MEDIA['code_file'] or 'none'}",
  )


def t_generate_photo(args: dict):
  p = str(args.get("prompt", "")).strip()
  if not p:
    return False, "photo prompt chahiye"
  return True, f"Photo saved at {do_generate_photo(p)}"


def t_edit_photo(args: dict):
  path = str(args.get("image_path", "")).strip()
  cap = str(args.get("caption", "")).strip()
  return True, f"Edited photo saved at {do_edit_photo(path, caption=cap)}"


def t_create_video(args: dict):
  path = str(args.get("image_path", "")).strip()
  sec = int(args.get("seconds", 3) or 3)
  return True, f"Video saved at {do_create_video(path, seconds=sec)}"


def t_code_studio(args: dict):
  inst = str(args.get("instruction", "")).strip()
  fname = str(args.get("filename", "moon_script.py") or "moon_script.py").strip()
  if not inst:
    return False, "code instruction chahiye"
  saved = generate_or_edit_code(inst, fname)
  return True, f"Code saved at {saved}"


reg(
    "open_app",
    "Launch an Android app by short name or package name.",
    "open_apps",
    {"app": ("string", "app name or package")},
    t_open_app,
    lambda a: f"launching app: {a.get('app')}",
)
reg(
    "note_action",
    "Add, list, or clear quick notes. action: 'add', 'list', or 'clear'.",
    "notes",
    {
        "action": ("string", "add, list, or clear"),
        "text": ("string", "note text"),
    },
    t_note_action,
    lambda a: f"notes ({a.get('action', 'list')})",
)
reg(
    "system_status",
    "Check active mode, session limits, voice status, and last media/code paths.",
    "status",
    {},
    t_system_status,
    lambda a: "checking system status",
)
reg(
    "generate_photo",
    "Generate an AI photo from a text prompt.",
    "media",
    {"prompt": ("string", "what photo to generate")},
    t_generate_photo,
    lambda a: f"generating AI photo: {a.get('prompt')}",
)
reg(
    "edit_photo",
    "Enhance brightness/contrast/sharpness and optionally add bottom caption to a photo.",
    "media",
    {
        "image_path": ("string", "optional path; uses last photo if empty"),
        "caption": ("string", "optional bottom caption"),
    },
    t_edit_photo,
    lambda a: "editing photo",
)
reg(
    "create_video",
    "Create a short MP4 motion video from a photo.",
    "media",
    {
        "image_path": ("string", "optional path; uses last photo if empty"),
        "seconds": ("integer", "duration in seconds (2-5)"),
    },
    t_create_video,
    lambda a: "creating video from photo",
)
reg(
    "write_or_edit_code",
    "Generate new code or edit an existing code file safely with backup.",
    "code_edit",
    {
        "instruction": ("string", "what code to write or how to edit"),
        "filename": ("string", "target filename, e.g. calculator.py"),
    },
    t_code_studio,
    lambda a: f"code studio -> {a.get('filename', 'moon_script.py')}",
)


def ensure_default_plugins() -> None:
  os.makedirs(PLUGIN_DIR, exist_ok=True)
  if not any(f.endswith(".json") for f in os.listdir(PLUGIN_DIR)):
    defaults = {
        "whatsapp": {
            "name": "whatsapp",
            "package": "com.whatsapp",
            "actions": [],
        },
        "youtube": {
            "name": "youtube",
            "package": "com.google.android.youtube",
            "actions": [],
        },
    }
    for n, p in defaults.items():
      with open(
          os.path.join(PLUGIN_DIR, n + ".json"), "w", encoding="utf-8"
      ) as f:
        json.dump(p, f, indent=2, ensure_ascii=False)


def load_plugins() -> None:
  for fn in sorted(os.listdir(PLUGIN_DIR)):
    if not fn.endswith(".json"):
      continue
    try:
      with open(os.path.join(PLUGIN_DIR, fn), encoding="utf-8") as f:
        p = json.load(f)
      pname = ascii_name(p.get("name", fn[:-5]))
      if p.get("package") and PKG.match(str(p["package"])):
        APPS[pname] = p["package"]
    except Exception as e:
      print(f"plugin '{fn}' load nahi hua: {e}")


def execute_tool(name: str, args: dict):
  t = TOOLS.get(name)
  if t is None:
    return False, "unknown tool"
  if not isinstance(args, dict):
    args = {}
  key = t["perm"]
  if key not in PERMS:
    PERMS[key] = "ask"
    save_perms()

  try:
    what = t["say"](args)
  except Exception:
    what = name

  mode = PERMS[key]
  if mode == "off":
    log(f"BLOCKED(off) {name} {args}")
    return False, f"BLOCKED: permission '{key}' off hai. Use: /perm {key} ask"
  if mode == "ask":
    try:
      ans = (
          input(f"\n[Moon Security] {what}\n  Allow? (y/n): ").strip().lower()
      )
    except (EOFError, KeyboardInterrupt):
      ans = "n"
    if ans not in ("y", "yes", "h", "ha", "haan"):
      log(f"DENIED {name} {args}")
      return False, "DENIED: user declined"

  print(f"  -> {what}")
  log(f"RUN {name} {args}")
  try:
    ok, out = t["fn"](args)
  except Exception as e:
    ok, out = False, f"error: {e}"
  return ok, ("OK: " if ok else "FAILED: ") + str(out)


# ==========================================
# 7. VOICE OUTPUT & GEMINI BRAIN
# ==========================================
def speak(text: str, enabled: bool) -> None:
  if not enabled or not text:
    return
  temp_path = None
  try:
    tts = gTTS(text=text, lang="hi")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".mp3") as fp:
      temp_path = fp.name
    tts.save(temp_path)
    if os.path.exists("/system/bin/am") or "ANDROID_ROOT" in os.environ:
      os.system(
          f"am start -a android.intent.action.VIEW -d 'file://{temp_path}' -t"
          " 'audio/mp3' >/dev/null 2>&1"
      )
  except Exception:
    pass
  finally:
    if temp_path and os.path.exists(temp_path):
      try:
        os.remove(temp_path)
      except Exception:
        pass


def gemini_tool_declarations():
  return [
      types.Tool(
          function_declarations=[
              {"name": n, "description": t["desc"], "parameters": t["schema"]}
              for n, t in TOOLS.items()
          ]
      )
  ]


def ask_moon(history: list[str], user_msg: str) -> str:
  safe_ok, reason = security_check(user_msg)
  if not safe_ok:
    return reason

  client = get_client()
  history.append(f"User: {user_msg}")
  prompt_text = "\n".join(history[-MEMORY_WINDOW:])

  res = client.models.generate_content(
      model=MODEL_NAME,
      contents=prompt_text,
      config=types.GenerateContentConfig(
          system_instruction=active_system_instruction(),
          temperature=0.7,
          tools=gemini_tool_declarations(),
      ),
  )

  tool_calls = getattr(res, "function_calls", None) or []
  if tool_calls:
    summaries = []
    for fc in tool_calls:
      _, out = execute_tool(fc.name, dict(fc.args or {}))
      summaries.append(f"Tool {fc.name} -> {out}")
    followup = client.models.generate_content(
        model=MODEL_NAME,
        contents=(
            prompt_text
            + "\n"
            + "\n".join(summaries)
            + "\nAb active mode ke hisaab se short aur natural jawab do."
        ),
        config=types.GenerateContentConfig(
            system_instruction=active_system_instruction(),
            temperature=0.65,
        ),
    )
    reply = (followup.text or "").strip()
  else:
    reply = (res.text or "").strip()

  if not reply:
    reply = "Main is baar jawab nahi bana paya."
  history.append(f"Moon: {reply}")
  return reply


# ==========================================
# 8. COMMANDS & MAIN LOOP
# ==========================================
HELP_TEXT = """
Moon Commands:
  /mode                  available modes dekho
  /mode <name>           mode badlo: close_friend | psychology | sports_physio | gym_trainer | girlfriend
  /think <topic>         self-thinker analysis + solution
  /code <file> <desc>    code generate ya edit karo (with backup)
  /perm                  permission panel
  /perm <key> <mode>     permission badlo (off / ask / allow)
  /off                   KILL-SWITCH: sab off
  /reset                 permissions, turns aur history reset
  /addapp <naam> <pkg>   naya app jodo
  /reload                plugins reload
  /voice                 gTTS voice ON/OFF
  /limits                limits aur turns dekho
  /notes                 saved notes dekho
  /media                 last photo/video/code paths dekho
  /help ya /exit         madad ya exit
"""


def handle_command(line: str, history: list[str]) -> bool:
  global VOICE_ENABLED, CURRENT_MODE
  parts = line.split()
  cmd = parts[0].lower()

  if cmd in ("/exit", "exit", "quit", "bye"):
    bye = "Systems standing by. Take care!"
    print(f"Moon: {bye}")
    speak(bye, VOICE_ENABLED)
    return False

  if cmd == "/mode":
    if len(parts) >= 2 and parts[1].lower() in MODES_PERSONA:
      CURRENT_MODE = parts[1].lower()
      print(f"Active mode set to: {CURRENT_MODE}")
      speak(f"{CURRENT_MODE} mode active.", VOICE_ENABLED)
    else:
      print("Modes:", ", ".join(MODES_PERSONA.keys()))
      print(f"Current: {CURRENT_MODE} | Use: /mode gym_trainer")
    return True

  if cmd == "/think":
    topic = line[len(parts[0]) :].strip()
    if not topic:
      print("Use: /think <apna sawal ya plan>")
      return True
    try:
      thought = self_think(topic)
      print(f"\nMoon [Thinker]:\n{thought}")
    except Exception as e:
      print(f"Thinker error: {e}")
    return True

  if cmd == "/code":
    if len(parts) < 3:
      print("Use: /code calculator.py simple python calculator with add/sub")
      return True
    fname = parts[1]
    desc = " ".join(parts[2:])
    try:
      out_file = generate_or_edit_code(desc, fname)
      print(f"Code ready: {out_file}")
    except Exception as e:
      print(f"Code studio error: {e}")
    return True

  if cmd == "/perm":
    if len(parts) == 3 and parts[2].lower() in PERM_MODES:
      k = parts[1].lower()
      if k in PERMS:
        PERMS[k] = parts[2].lower()
        save_perms()
        print(f"Updated: {k} = {PERMS[k]}")
      else:
        print(f"'{k}' nahi mila.")
    else:
      show_panel()
    return True

  if cmd == "/off":
    for k in PERMS:
      PERMS[k] = "off"
    save_perms()
    print("Sab kuch OFF. Chalu karne ke liye: /perm naam ask")
    return True

  if cmd == "/reset":
    PERMS.clear()
    PERMS.update(DEFAULT_PERMS)
    sync_perms()
    history.clear()
    SESSION_META["turns_used"] = 0
    print("Reset complete.")
    return True

  if cmd == "/addapp":
    if len(parts) == 3 and PKG.match(parts[2]):
      n = ascii_name(parts[1])
      path = os.path.join(PLUGIN_DIR, n + ".json")
      APPS[n] = parts[2]
      with open(path, "w", encoding="utf-8") as f:
        json.dump({"name": n, "package": parts[2], "actions": []}, f, indent=2)
      print(f"'{n}' added.")
    else:
      print("Format: /addapp naam com.example.package")
    return True

  if cmd == "/reload":
    load_plugins()
    sync_perms()
    print("Plugins reloaded.")
    return True

  if cmd == "/voice":
    VOICE_ENABLED = (
        (parts[1].lower() == "on") if len(parts) > 1 else (not VOICE_ENABLED)
    )
    print(f"Voice: {'ON' if VOICE_ENABLED else 'OFF'}")
    return True

  if cmd == "/limits":
    print(
        f"Mode: {CURRENT_MODE} | Turns: {SESSION_META['turns_used']}/{MAX_TURNS}"
        f" | Words: ~{MAX_WORDS} | Voice: {'ON' if VOICE_ENABLED else 'OFF'}"
    )
    return True

  if cmd == "/notes":
    notes = load_notes()
    print("\n".join(notes[-10:]) if notes else "Koi note nahi hai.")
    return True

  if cmd == "/media":
    print(
        f"Last photo: {LAST_MEDIA['photo'] or 'none'}\n"
        f"Last video: {LAST_MEDIA['video'] or 'none'}\n"
        f"Last code: {LAST_MEDIA['code_file'] or 'none'}"
    )
    return True

  print(HELP_TEXT)
  return True


def init_moon() -> None:
  for d in (PLUGIN_DIR, MEDIA_DIR, CODE_DIR, BACKUP_DIR):
    os.makedirs(d, exist_ok=True)
  PERMS.clear()
  PERMS.update(load_perms())
  ensure_default_plugins()
  load_plugins()
  sync_perms()


def main() -> None:
  init_moon()
  try:
    get_client()
  except Exception as e:
    print(f"Setup Error: {e}")
    return

  print(f"Moon online [mode={CURRENT_MODE}]. Type /help for all commands.")
  speak("Moon online.", VOICE_ENABLED)

  history: list[str] = []
  while True:
    if SESSION_META["turns_used"] >= MAX_TURNS:
      msg = f"Session limit ({MAX_TURNS} turns) poori ho gayi."
      print(f"\nMoon: {msg}")
      speak(msg, VOICE_ENABLED)
      break

    try:
      line = input(f"\nAap [{CURRENT_MODE}]: ").strip()
    except (EOFError, KeyboardInterrupt):
      print()
      break

    if not line:
      continue
    if line.startswith("/") or line.lower() in ("exit", "quit", "bye"):
      if not handle_command(line, history):
        break
      continue

    SESSION_META["turns_used"] += 1
    try:
      reply = ask_moon(history, line)
    except Exception as e:
      reply = f"Error: {e}"

    print(f"Moon ({SESSION_META['turns_used']}/{MAX_TURNS}): {reply}")
    speak(reply, VOICE_ENABLED)


if __name__ == "__main__":
  main()
