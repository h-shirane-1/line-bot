"""
Google Calendar OAuth認証セットアップスクリプト
このスクリプトを一度だけ実行してtoken.jsonを生成します
"""
import os
from google_auth_oauthlib.flow import InstalledAppFlow
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request

SCOPES = ["https://www.googleapis.com/auth/calendar"]
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CREDENTIALS_FILE = os.path.join(BASE_DIR, "credentials.json")
TOKEN_FILE = os.path.join(BASE_DIR, "token.json")

def main():
    creds = None

    if not os.path.exists(CREDENTIALS_FILE):
        print("エラー: credentials.json が見つかりません")
        print(f"場所: {CREDENTIALS_FILE}")
        print("Google Cloud Console からダウンロードして同じフォルダに置いてください")
        return

    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)

        with open(TOKEN_FILE, "w") as token:
            token.write(creds.to_json())
        print(f"認証成功！ token.json を保存しました: {TOKEN_FILE}")
    else:
        print("すでに有効なtoken.jsonがあります！")

if __name__ == "__main__":
    main()
