import hmac
import hashlib
import base64
import json
import requests
import datetime
import os
from flask import Flask, request, abort
from google import genai
from google.genai import types
from apscheduler.schedulers.background import BackgroundScheduler
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

app = Flask(__name__)

# ========================================
# 設定（環境変数 or 直接記述）
# ========================================
LINE_CHANNEL_SECRET       = os.environ.get("LINE_CHANNEL_SECRET",       "0703fd25c0e8cf8d839319648c5ac6f0")
LINE_CHANNEL_ACCESS_TOKEN = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "xGF3QFhBJfmnMtsYBNO6HPWfGLZVCAFg+RvVHdNZWSOPnSAZ3zFUhgfnAxDO+Uuf3Jw4mDUC9pu5LePlZ3eRm3tH3/OWJVvuvPtJwNfNCQQetBMFyBRI7hqpXdK4RBMyw5WMXNtWXgzZvc9Y39TRDAdB04t89/1O/w1cDnyilFU=")
GEMINI_API_KEY            = os.environ.get("GEMINI_API_KEY",            "AIzaSyB86AIoZaiiGs6GC1cUWEsWrD9unRY2AG0")
REMIND_MINUTES_BEFORE     = 60
MODEL_NAME                = "gemini-2.5-flash"
PORT                      = int(os.environ.get("PORT", 8000))
# ========================================

client = genai.Client(api_key=GEMINI_API_KEY)

conversation_history = {}
known_group_ids = set()

# ========================================
# Google Calendar
# ========================================
SCOPES     = ["https://www.googleapis.com/auth/calendar"]
TOKEN_FILE = os.path.join(os.path.dirname(__file__), "token.json")

def get_calendar_service():
    creds = None
    # Railway: 環境変数からトークン取得
    token_json_str = os.environ.get("GOOGLE_TOKEN_JSON")
    if token_json_str:
        creds = Credentials.from_authorized_user_info(json.loads(token_json_str), SCOPES)
    # ローカル: token.jsonファイルから取得
    elif os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
    else:
        return None
    return build("calendar", "v3", credentials=creds)

def fetch_events(days=7):
    service = get_calendar_service()
    if not service:
        return []
    now = datetime.datetime.utcnow()
    end = now + datetime.timedelta(days=days)
    result = service.events().list(
        calendarId="primary",
        timeMin=now.isoformat() + "Z",
        timeMax=end.isoformat() + "Z",
        singleEvents=True,
        orderBy="startTime"
    ).execute()
    return result.get("items", [])

def create_event(title, start_str, end_str):
    service = get_calendar_service()
    if not service:
        return False
    event = {
        "summary": title,
        "start": {"dateTime": start_str, "timeZone": "Asia/Tokyo"},
        "end":   {"dateTime": end_str,   "timeZone": "Asia/Tokyo"},
    }
    service.events().insert(calendarId="primary", body=event).execute()
    return True

def format_events(events):
    if not events:
        return "予定はありません。"
    lines = []
    for e in events:
        start = e.get("start", {})
        dt = start.get("dateTime", start.get("date", ""))
        if "T" in dt:
            dt_obj = datetime.datetime.fromisoformat(dt)
            dt_str = dt_obj.strftime("%m/%d(%a) %H:%M")
        else:
            dt_str = dt
        lines.append(f"・{dt_str}  {e.get('summary', '（タイトルなし）')}")
    return "\n".join(lines)

# ========================================
# リマインダー
# ========================================
def check_reminders():
    if not known_group_ids:
        return
    try:
        events = fetch_events(days=1)
        now = datetime.datetime.now(datetime.timezone.utc)
        for event in events:
            start = event.get("start", {}).get("dateTime")
            if not start:
                continue
            dt = datetime.datetime.fromisoformat(start)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            diff = (dt - now).total_seconds() / 60
            if REMIND_MINUTES_BEFORE - 1 <= diff <= REMIND_MINUTES_BEFORE + 1:
                title = event.get("summary", "予定")
                msg = f"⏰ リマインド：{REMIND_MINUTES_BEFORE}分後に「{title}」があります！"
                for gid in known_group_ids:
                    push_message(gid, msg)
    except Exception as e:
        print(f"[リマインダーエラー] {e}")

# ========================================
# LINE API
# ========================================
def verify_signature(body: bytes, signature: str) -> bool:
    h = hmac.new(LINE_CHANNEL_SECRET.encode("utf-8"), body, hashlib.sha256).digest()
    return base64.b64encode(h).decode("utf-8") == signature

def reply_message(reply_token: str, text: str):
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {LINE_CHANNEL_ACCESS_TOKEN}"
    }
    res = requests.post(
        "https://api.line.me/v2/bot/message/reply",
        headers=headers,
        json={"replyToken": reply_token, "messages": [{"type": "text", "text": text}]}
    )
    if res.status_code != 200:
        print(f"[LINE APIエラー] {res.status_code}: {res.text}")

def push_message(group_id: str, text: str):
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {LINE_CHANNEL_ACCESS_TOKEN}"
    }
    requests.post(
        "https://api.line.me/v2/bot/message/push",
        headers=headers,
        json={"to": group_id, "messages": [{"type": "text", "text": text}]}
    )

# ========================================
# Gemini（Function Calling付き）
# ========================================
CALENDAR_TOOLS = [
    types.Tool(function_declarations=[
        types.FunctionDeclaration(
            name="get_calendar_events",
            description="Googleカレンダーから予定を取得する。予定・スケジュールを聞かれたら必ず呼び出す。",
            parameters={
                "type": "object",
                "properties": {
                    "days": {
                        "type": "integer",
                        "description": "何日分の予定を取得するか（デフォルト7）"
                    }
                }
            }
        ),
        types.FunctionDeclaration(
            name="add_calendar_event",
            description="Googleカレンダーに新しい予定を追加する。予定の登録・追加を頼まれたら呼び出す。",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "予定のタイトル"},
                    "start": {"type": "string", "description": "開始日時 例: 2026-03-21T15:00:00+09:00"},
                    "end":   {"type": "string", "description": "終了日時 例: 2026-03-21T16:00:00+09:00"}
                },
                "required": ["title", "start", "end"]
            }
        )
    ])
]

SYSTEM_INSTRUCTION = (
    "あなたはLINEグループのAIアシスタントBot-kunです。hiroさんとその奥さんの質問に日本語で丁寧に答えてください。"
    "予定・スケジュール・カレンダーに関する質問には、必ずget_calendar_eventsを呼び出してGoogleカレンダーから情報を取得してください。"
    "予定の追加・登録を頼まれたときはadd_calendar_eventを呼び出してください。"
    f"今日の日付は {datetime.date.today().strftime('%Y年%m月%d日')} です。"
    "返答は簡潔にまとめてください。"
)

def process_with_gemini(conv_id: str, user_text: str) -> str:
    if conv_id not in conversation_history:
        conversation_history[conv_id] = []

    history = conversation_history[conv_id]
    history.append(types.Content(role="user", parts=[types.Part(text=user_text)]))

    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTION,
        tools=CALENDAR_TOOLS,
        tool_config=types.ToolConfig(
            function_calling_config=types.FunctionCallingConfig(mode="AUTO")
        )
    )

    for _ in range(5):
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=history,
            config=config
        )

        candidate = response.candidates[0]
        history.append(candidate.content)

        fn_part = None
        for part in candidate.content.parts:
            if part.function_call and part.function_call.name:
                fn_part = part
                break

        if fn_part is None:
            break

        fn_name = fn_part.function_call.name
        fn_args = dict(fn_part.function_call.args)
        print(f"[Function Call] {fn_name}({fn_args})")

        if fn_name == "get_calendar_events":
            events = fetch_events(days=int(fn_args.get("days", 7)))
            result = format_events(events)
        elif fn_name == "add_calendar_event":
            ok = create_event(fn_args["title"], fn_args["start"], fn_args["end"])
            result = f"予定「{fn_args['title']}」を追加しました！" if ok else "カレンダーへの追加に失敗しました。"
        else:
            result = "不明な操作です。"

        print(f"[Function Result] {result[:80]}")

        history.append(types.Content(
            role="user",
            parts=[types.Part(
                function_response=types.FunctionResponse(
                    name=fn_name,
                    response={"result": result}
                )
            )]
        ))

    if len(history) > 20:
        conversation_history[conv_id] = history[-20:]

    return response.text

# ========================================
# Webhook
# ========================================
@app.route("/webhook", methods=["POST"])
def webhook():
    signature = request.headers.get("X-Line-Signature", "")
    body = request.get_data()

    if not verify_signature(body, signature):
        abort(400)

    data = json.loads(body)

    for event in data.get("events", []):
        if event.get("type") != "message":
            continue
        if event.get("message", {}).get("type") != "text":
            continue

        user_text   = event["message"]["text"]
        reply_token = event["replyToken"]
        source      = event.get("source", {})

        if source.get("type") == "group":
            conv_id = source["groupId"]
            known_group_ids.add(conv_id)
        elif source.get("type") == "room":
            conv_id = source["roomId"]
        else:
            conv_id = source["userId"]

        print(f"受信: {user_text}")
        try:
            reply_text = process_with_gemini(conv_id, user_text)
        except Exception as e:
            print(f"[Geminiエラー] {e}")
            reply_text = "申し訳ありません、エラーが発生しました。もう一度試してください。"
        print(f"返信: {reply_text[:60]}...")
        reply_message(reply_token, reply_text)

    return "OK"

# ========================================
# 起動
# ========================================
if __name__ == "__main__":
    scheduler = BackgroundScheduler(timezone="Asia/Tokyo")
    scheduler.add_job(check_reminders, "interval", minutes=1)
    scheduler.start()
    print(f"LINE Bot サーバーを起動します（ポート: {PORT}）")
    app.run(host="0.0.0.0", port=PORT, debug=False)
