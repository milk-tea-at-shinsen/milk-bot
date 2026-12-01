#=========================
# ライブラリのインポート
#=========================
import discord
from discord.ext import commands
from discord.ui import View, Select
import asyncio
from datetime import datetime, timedelta, timezone
import os
import json
import emoji
from enum import Enum
import csv
from google.cloud import vision
from google.oauth2 import service_account
from google import genai
from google.genai import types
import aiohttp
import requests
from functools import wraps
import inspect
from dotenv import load_dotenv
import audioop
import tempfile
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from ibm_watson import SpeechToTextV1
from ibm_cloud_sdk_core.authenticators import IAMAuthenticator
import threading

load_dotenv()

#=====Botの準備=====
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.guilds = True
bot = commands.Bot(command_prefix="!", intents=intents)
print(f"Pycord version: {discord.__version__}")

#=====サービスアカウントキーの読込=====
#---Vision API---
key_path = os.environ["GOOGLE_APPLICATION_CREDENTIALS_JSON"]
with open(key_path, 'r') as f:
    info = json.load(f)
credentials = service_account.Credentials.from_service_account_info(info)
vision_client = vision.ImageAnnotatorClient(credentials=credentials)

#---Gemini API---
gemini_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

#===================================
# 定数・グローバル変数・辞書の準備
#===================================
#=====タイムゾーンの指定=====
JST = timezone(timedelta(hours=9), "JST")

#=====AI関係定数=====
#---エラーメッセージ---
AI_ERROR_MESSAGE = (
    "⚠️ごめんね、みるぼ、ちょっと調子が悪いみたいにゃ〜💦\n"
    "しばらく時間を置いてから、もう一度試してみてね"
)

#---添付ファイル容量制限値---
AI_ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024  # 10MB

#---添付ファイル種類制限---
AI_ATTACHMENT_MIME_TYPES = [
    "image/png",
    "image/jpeg",
    "image/jpg",
    "image/gif",
    "image/webp",
    "application/pdf",
    ""
]

#---添付ファイル数制限エラーメッセージ---
AI_ATTACHMENT_COUNT_ERROR_MESSAGE = (
    "⚠️ごめんね、みるぼが読める添付ファイルは1回に1つまでにゃ〜💦"
)

#---添付ファイル容量制限エラーメッセージ---
AI_ATTACHMENT_SIZE_ERROR_MESSAGE = (
    "⚠️ごめんね、添付ファイルは10MBまでにしてほしいにゃ〜💦"
)

#---添付ファイル種類制限エラーメッセージ---
AI_ATTACHMENT_TYPE_ERROR_MESSAGE = (
    "⚠️ごめんね、みるぼが読めるのは画像(png, jpeg, gif, webp)と\n"
    "pdf、csvだけなんだにゃ〜💦"
)

#---会議ログ生成プロンプト---
AI_MAKE_MEETING_SUMMARY_PROMPT =f"""
以下は、Discordの会議ログです。
内容を分析し、以下のガイドラインに従って議事録を作成してください。

--- 前提条件 ---
- あなたはプロの議事録作成アシスタントです
- 会議の内容を正確に把握し、要点を簡潔にまとめてください
- 音声認識による誤認識の可能性や、話し手による言い間違いの可能性も考慮し、文脈から正しい内容を推測してください
- 会話中に出てくる固有名詞は、中国の(歴史上の)地名もしくは建築物の可能性が高いものとして、STTの結果を適宜修正してください
- 味方陣営の同盟は、夜叉黎明（夜叉/やしゃ）、遊騎士（あそばないと）、猛虎三珍（猛虎/もうこ）、天空の城（天空/てんくう）です
- 敵陣営の同盟は、Aldea（アルデア）、奏（かなで）、鬼我無常（無常/むじょう）、飛信隊（ひしんたい）です
- 出力は指定した4項目の見出しと、その内容のみとし、前置きや結びの言葉、メタ情報などは一切含めないでください
- 4項目の順番は入れ替えないでください
- 全体の文字数は、Markdown記法や空白などを含めて最大4000文字以内に収めてください

--- 出力内容 ---
### 会議概要
- 日時、参加者を記載
### 議題
- 会議の主なテーマを記載
### 議事概要
- 議事内容を構造化し、要約して箇条書きで記載
### 決定事項
- 合意・決定した事項や次回までの検討事項を記載
- 該当がない場合は「特になし」と記載

--- 出力フォーマット ---
- Markdown記法で記載してください
- 見出しのレベルは###を使用し、###の後に半角スペースを入れてください
- 箇条書きには-を使用し、-の後に半角スペースを入れてください
- コードブロック(```)は使用しないでください

--- 会議ログ ---
"""

#=====録音セッション=====
active_meeting_session = None

#=====辞書プリセット処理=====
def preset_dict(guild_id):
    # 統合辞書にサーバーidが登録されていなければ、空の辞書を作成
    if guild_id not in all_data:
        print("[all_data presetting: guild: {guild_id}]")
        all_data[guild_id] = {
            "reminders": {},
            "votes": {},
            "proxy_votes": {},
            "make_list_channels": [],
            "log_texts": {},
            "ai_chat_channels": [],
            "npc_attack_plans": {},
            "operation_plans": {}
        }
        save_all_data()

#=====追加・削除辞書の初期化処理=====
def initialize_new_dict():
    for guild_id in all_data:
        # 旧rec_sessions辞書が残っている場合は削除
        if "rec_sessions" in all_data[guild_id]:
                del all_data[guild_id]["rec_sessions"]
        # log_texts辞書がない場合は追加
        if "log_texts" not in all_data[guild_id]:
                all_data[guild_id]["log_texts"] = {}
        # ai_chat_channelsリストがない場合は追加
        if "ai_chat_channels" not in all_data[guild_id]:
                all_data[guild_id]["ai_chat_channels"] = []
        # npc_attack_plans辞書がない場合は追加
        if "npc_attack_plans" not in all_data[guild_id]:
                all_data[guild_id]["npc_attack_plans"] = {}
        # operation_plans辞書がない場合は追加
        if "operation_plans" not in all_data[guild_id]:
                all_data[guild_id]["operation_plans"] = {}
        print(f"all_data: {all_data}")
        
#===============
# 共通処理関数
#===============
#---------------
# デコレーター
#---------------
#=====スラッシュコマンドの引数整理=====
def clean_slash_options(func):
    @wraps(func)
    async def wrapper(ctx, *args, **kwargs):
        for key, value in kwargs.items():
            if isinstance(value, discord.Option):
                kwargs[key] = None
        return await func(ctx, *args, **kwargs)
    return wrapper

#---------------
# 辞書関係
#---------------
#=====辞書読込共通処理=====
def load_data(data):
    try:
        # jsonが存在すれば
        if os.path.exists(f"./data/{data}.json"):
            # fileオブジェクト変数に格納
            with open(f"./data/{data}.json", "r", encoding = "utf-8") as file:
                print(f"loaded dict: {datetime.now(JST)} - {data}")
                return json.load(file)
        else:
            #jsonが存在しない場合は、戻り値を空の辞書にする
            print(f"dict {data}: not exist")
            return {}
    except Exception as e:
        print(f"dict {data}: load error: {e}")
        return {}
    
#=====各辞書読込前処理=====
#---統合辞書---
raw_data = load_data("all_data")
try:
    if raw_data:
        print("exist raw_data")
        all_data = {int(key): value for key, value in raw_data.items()}
        print(f"all_data: {all_data}")
        for guild_id, guild_dict in all_data.items():
            # リマインダー辞書キーのdtをdatetime型に戻す
            all_data[guild_id]["reminders"] = {datetime.fromisoformat(key): value for key, value in guild_dict["reminders"].items()}
            # 攻城予定辞書キーのdtをdatetime型に戻す
            all_data[guild_id]["npc_attack_plans"] = {datetime.fromisoformat(key): value for key, value in guild_dict["npc_attack_plans"].items()}
            # 作戦予定辞書キーのdtをdatetime型に戻す
            all_data[guild_id]["operation_plans"] = {datetime.fromisoformat(key): value for key, value in guild_dict["operation_plans"].items()}
            # 投票辞書キーのmsg_idをint型に戻す
            all_data[guild_id]["votes"] = {int(key): value for key, value in guild_dict["votes"].items()}
            # 代理投票辞書キーのmsg_idをint型に戻す
            all_data[guild_id]["proxy_votes"] = {int(key): value for key, value in guild_dict["proxy_votes"].items()}
    else:
        print("not exist raw_data")
        all_data = {}
except Exception as e:
    print(f"raw_data convert error: {e}")
    all_data = {}

print(f"dict all_data: {all_data}")

#=====辞書をjsonファイルに保存=====
def export_data(data: dict, name: str):
    try:
        # 指定ディレクトリがなければ作成する
        os.makedirs(f"./data", exist_ok=True)
        #jsonファイルを開く（存在しなければ作成する）
        with open(f"./data/{name}.json", "w", encoding = "utf-8") as file:
            # jsonファイルを保存
            json.dump(data, file, ensure_ascii=False, indent=2)
        print(f"saved dict: {datetime.now(JST)} - {name}")
    except Exception as e:
        print(f"saving dict error: {e}")

#=====jsonファイル保存前処理=====
#---統合辞書---
def save_all_data():
    print("[start: save_all_data]")
    data_to_save = {}

    for guild_id, guild_dict in all_data.items():
        data_to_save[guild_id] = guild_dict.copy()

        # reminders辞書のdatetime型をisoformatに直してから保存
        data_to_save[guild_id]["reminders"] = {dt.isoformat(): value for dt, value in guild_dict["reminders"].items()}
        # npc_attack_plans辞書のdatetime型をisoformatに直してから保存
        data_to_save[guild_id]["npc_attack_plans"] = {dt.isoformat(): value for dt, value in guild_dict["npc_attack_plans"].items()}
        # operation_plans辞書のdatetime型をisoformatに直してから保存
        data_to_save[guild_id]["operation_plans"] = {dt.isoformat(): value for dt, value in guild_dict["operation_plans"].items()}
        # log_texts辞書を空にしてから保存
        data_to_save[guild_id]["log_texts"] = {}

    print(f"data_to_save: {data_to_save}")
    export_data(data_to_save, "all_data")

# #---リマインダー---
# def save_reminders():
#     reminders_to_save = {dt.isoformat(): value for dt, value in reminders.items()}
#     export_data(reminders_to_save, "reminders")

# #---投票---
# def save_votes():
#     export_data(votes, "votes")

# #---代理投票---
# def save_proxy_votes():
#     export_data(proxy_votes, "proxy_votes")

# #---リスト化対象チャンネル---
# def save_make_list_channels():
#     export_data(make_list_channels, "make_list_channels")

#=====辞書への登録処理=====
#---リマインダー辞書---
def add_reminder(guild_id, dt, repeat, interval, channel_id, msg):
    reminders = all_data[guild_id]["reminders"]
    # 日時が辞書になければ辞書に行を追加
    if dt not in reminders:
        reminders[dt] = []
    # 辞書に項目を登録
    reminders[dt].append(
        {"repeat": repeat,
         "interval": interval,
         "channel_id": channel_id,
         "msg": msg}
    )
    # json保存前処理
    save_all_data()

#---投票辞書---
def add_vote(guild_id, msg_id, question, reactions, options, channel_id=None):
    votes = all_data[guild_id]["votes"]

    if channel_id is None:
        channel_id = votes[msg_id]["channel_id"]

    # 辞書に項目を登録
    votes[msg_id] = {
        "channel_id": channel_id,
        "question": question,
        "reactions": reactions,
        "options": options
    }

    # json保存前処理
    save_all_data()

#---代理投票辞書---
def add_proxy_vote(guild_id, msg_id, voter, agent_id, opt_idx):
    print("[start: add_proxy_vote]")
    proxy_votes = all_data[guild_id]["proxy_votes"]
    # msg_idが辞書になければ辞書に行を追加
    if msg_id not in proxy_votes:
        proxy_votes[msg_id] = {}
    
    # 辞書に項目を登録
    proxy_votes[msg_id][voter] = {
        "agent_id": agent_id,
        "opt_idx": opt_idx
    }

    # json保存前処理
    save_all_data()

#---リスト化対象チャンネルリスト---
def add_make_list_channel(guild_id, channel_id):
    make_list_channels = all_data[guild_id]["make_list_channels"]
    # リストに項目を登録
    if channel_id not in make_list_channels:
        make_list_channels.append(channel_id)
        print(f"make_list_channels: {make_list_channels}")

    # json保存前処理
    save_all_data()

#---AIチャットチャンネルリスト---
def add_ai_channel(guild_id, channel_id):
    ai_chat_channels = all_data[guild_id]["ai_chat_channels"]
    # リストに項目を登録
    if channel_id not in ai_chat_channels:
        ai_chat_channels.append(channel_id)
        print(f"ai_chat_channels: {ai_chat_channels}")

    # json保存前処理
    save_all_data()

#---ログテキスト辞書---
def add_log_text(guild_id, channel_id):
    print("[start: add_log_text]")

    log_texts = all_data[guild_id]["log_texts"]
    # channel_idが辞書になければ辞書に行を追加
    if channel_id not in log_texts:
        log_texts[channel_id] = []

#---攻城予定辞書---
def add_npc_attack_plan(guild_id, dt, target, main_force, tank_unit, comment=None):
    npc_attack_plans = all_data[guild_id]["npc_attack_plans"]
    # 日時が辞書になければ辞書に行を追加
    if dt not in npc_attack_plans:
        npc_attack_plans[dt] = []
    # 辞書に項目を登録
    npc_attack_plans[dt].append(
        {"target": target,
         "main_force": main_force,
         "tank_unit": tank_unit,
         "comment": comment}
    )
    # json保存前処理
    save_all_data()

#=====辞書からの削除処理=====
#---リマインダー辞書---
def remove_reminder(guild_id, dt, idx=None):
    reminders = all_data[guild_id]["reminders"]
    # idxがNoneの場合は日時全体を削除、そうでなければ指定インデックスの行を削除
    if idx is None:
        if dt in reminders:
            removed = reminders[dt]
            del reminders[dt]
            #save_reminders()
            save_all_data()
            print(f"リマインダーを削除: {dt.strftime('%Y/%m/%d %H:%M')}")
            return removed
        else:
            print(f"削除対象のリマインダーがありません")
            return None
    else:
        if dt in reminders and 0 <= (idx-1) < len(reminders[dt]):
            removed = reminders[dt].pop(idx-1)
            # 値が空の日時全体を削除
            if not reminders[dt]:
                del reminders[dt]
            #save_reminders()
            save_all_data()
            print(f"リマインダーを削除: {dt.strftime('%Y/%m/%d %H:%M')} - {removed['msg']}")
            return removed
        else:
            print(f"削除対象のリマインダーがありません")
            return None

#---投票辞書---
def remove_vote(guild_id, msg_id):
    print("[start: remove_vote]")
    votes = all_data[guild_id]["votes"]
    if msg_id in votes:
        removed = votes[msg_id]
        del votes[msg_id]
        #save_votes()
        save_all_data()
        print(f"投票を削除: {removed['question']}")
        return removed
    else:
        print(f"削除対象の投票がありません")
        return None
        
#---代理投票辞書---
def remove_proxy_vote(guild_id, msg_id):
    print("[start: remove_proxy_vote]")
    proxy_votes = all_data[guild_id]["proxy_votes"]
    if msg_id in proxy_votes:
        removed = proxy_votes[msg_id]
        del proxy_votes[msg_id]
        #save_proxy_votes()
        save_all_data()
        print(f"代理投票({msg_id})を削除しました")
        return removed
    else:
        print(f"削除対象の代理投票がありません")
        return None

#---リスト化対象チャンネルリスト---
def remove_make_list_channel(guild_id, channel_id, channel_name):
    print("[start: remove_make_list_channel]")
    make_list_channels = all_data[guild_id]["make_list_channels"]
    if channel_id in make_list_channels:
        make_list_channels.remove(channel_id)
        #save_make_list_channels()
        save_all_data()
        print(f"リスト化対象から削除: {channel_name}")
        return channel_name
    else:
        print(f"削除対象のチャンネルがありません")
        return None

#---AIチャットチャンネルリスト---
def remove_ai_channel(guild_id, channel_id, channel_name):
    print("[start: remove_ai_channel]")
    ai_chat_channels = all_data[guild_id]["ai_chat_channels"]
    if channel_id in ai_chat_channels:
        ai_chat_channels.remove(channel_id)
        #save_ai_chat_channels()
        save_all_data()
        print(f"リスト化対象から削除: {channel_name}")
        return channel_name
    else:
        print(f"削除対象のチャンネルがありません")
        return None

#---ログテキスト辞書---
def remove_log_text(guild_id, channel_id, channel_name):
    print("[start: remove_log_texts]")
    log_texts = all_data[guild_id]["log_texts"]
    if channel_id in log_texts:
        del log_texts[channel_id]
        print(f"{channel_name}の録音セッションを終了")
        return
    else:
        print(f"{channel_name}の録音セッションがありません")
        return

#---攻城予定辞書---
def remove_npc_attack_plan(guild_id, dt, idx=None):
    npc_attack_plans = all_data[guild_id]["npc_attack_plans"]
    # idxがNoneの場合は日時全体を削除、そうでなければ指定インデックスの行を削除
    if idx is None:
        if dt in npc_attack_plans:
            removed = npc_attack_plans[dt]
            del npc_attack_plans[dt]
            save_all_data()
            print(f"攻城予定を削除: {dt.strftime('%Y/%m/%d %H:%M')}")
            return removed
        else:
            print(f"削除対象の攻城予定がありません")
            return None
    else:
        if dt in npc_attack_plans and 0 <= (idx-1) < len(npc_attack_plans[dt]):
            removed = npc_attack_plans[dt].pop(idx-1)
            # 値が空の日時全体を削除
            if not npc_attack_plans[dt]:
                del npc_attack_plans[dt]
            save_all_data()
            print(f"攻城予定を削除: {dt.strftime('%Y/%m/%d %H:%M')} - {removed['target']}")
            return removed
        else:
            print(f"削除対象の攻城予定がありません")
            return None

#---代理投票辞書からの個別投票除外---
def cancel_proxy_vote(guild_id, msg_id, voter, agent_id):
    print("[start: cancel_proxy_vote]")
    proxy_votes = all_data[guild_id]["proxy_votes"]
    if msg_id in proxy_votes:
        # 該当する投票を取り出して投票者と代理人が一致するものを削除
        for key, value in proxy_votes[msg_id].items():
            if (key, value["agent_id"]) == (voter, agent_id):
                removed = proxy_votes[msg_id][voter]
                del proxy_votes[msg_id][voter]
                #save_proxy_votes()
                save_all_data()
                print(f"{voter}の代理投票({msg_id})をキャンセルしました")
                return removed
            else:
                print(f"キャンセル対象の代理投票がありません")
                return None
    else:
        print(f"キャンセル対象の代理投票がありません")
        return None

#---------------
# AI関係処理
#---------------
#=====AIへの発注処理=====
def ai_handler(prompt, text, attachment_part=None):
    contexts = f"{prompt}\n{text}"
    search_tool = types.Tool(google_search=types.GoogleSearch())
    config = types.GenerateContentConfig(tools=[search_tool])
    contents = [contexts]
    contents.append(attachment_part) if attachment_part is not None else None
    response = gemini_client.models.generate_content(
        model="gemini-2.5-flash",
        contents=contents,
        config=config
    )
    return response.text

#=====AIに渡す添付ファイルの取得・確認処理=====
async def get_ai_attachment(message):
    # 添付ファイルがない場合はNoneを返す
    if not message.attachments:
        return None, None
    
    # 添付ファイルが複数ある場合はエラーを返す
    if len(message.attachments) > 1:
        return None, AI_ATTACHMENT_COUNT_ERROR_MESSAGE

    # メッセージから添付ファイルを取得
    attachment = message.attachments[0]
    
    # 添付ファイルのサイズが10MBを超える場合はエラーを返す
    if attachment.size > AI_ATTACHMENT_MAX_BYTES:
        return None, AI_ATTACHMENT_SIZE_ERROR_MESSAGE

    # CSVはテキストとして読み込む
    mime_type = (
        (attachment.content_type or "")
        .split(";", 1)[0]
        .strip()
        .lower()
    )
    is_csv = (
        attachment.filename.lower().endswith(".csv")
        or mime_type in ("text/csv", "application/csv", "text/x-csv")
    )

    if is_csv:
        raw = await attachment.read()

        # UTF-8（BOM付き含む）と、日本語ExcelのCP932に対応
        csv_text = None
        for encoding in ("utf-8-sig", "cp932"):
            try:
                csv_text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue

        if csv_text is None:
            return None, (
                "⚠️CSVの文字コードを読み取れなかったよ。\n"
                "UTF-8で保存して、もう一度添付してね"
            )

        if not csv_text.strip():
            return None, "⚠️CSVファイルの中身が空だよ"

        attachment_part = types.Part.from_text(
            text=(
                "以下は添付されたCSVの内容です。\n"
                "ユーザーの依頼に沿って、このデータを参照してください。\n\n"
                f"{csv_text}"
            )
        )
        return attachment_part, None

    # 添付ファイルの種類が指定されたもの以外の場合はエラーを返す
    if attachment.content_type not in AI_ATTACHMENT_MIME_TYPES:
        return None, AI_ATTACHMENT_TYPE_ERROR_MESSAGE

    # 添付ファイルをパッケージングして返す
    attachment_part = types.Part.from_bytes(
        data=await attachment.read(),
        mime_type=attachment.content_type
    )
    return attachment_part, None

#=====メッセージからログを生成=====
def messages_to_events(messages):
    # メッセージをログに記録
    events = []
    for message in messages:
        events.append({
            "time": message.created_at,
            "name": message.author.nick or message.author.display_name or message.author.name,
            "text": message.content.strip()
        })
    
    return events

#=====AI渡し用にログ辞書をテキスト化=====
def events_to_text(events):
    # ログをテキスト化
    lines = [f"{item['time'].astimezone(JST).strftime('%Y/%m/%d %H:%M:%S')} {item['name']}: {item['text']}" for item in events]
    text = "\n".join(lines)

    return text

#=====AIエラー通知処理=====
async def notify_ai_error(status_message, error):
    print(f"AI error ({type(error).__name__}): {error}")
    await status_message.edit(content=AI_ERROR_MESSAGE)

#---------------
# その他共通処理
#---------------
#=====CSV作成処理=====
def make_csv(filename, rows, meta=None, header=None):
    print("[start: make_csv]")
    with open(filename, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        # metaの書込
        if meta:
            for key, value in meta.items():
                writer.writerow([f"#{key}: {value}"])
        # headerの書込
        if header:
            writer.writerow(header)
        # rowsの書込
        writer.writerows(rows)

#=====範囲を指定してメッセージのリストを作成=====
async def collect_message(channel, counts=None, minutes=None, exclude_bot=True):
    # 返信先メッセージをリストに格納
    messages = []
    
    try:
        if counts:
            counts = int(counts)
    except:
        counts = None
    
    try:
        if minutes:
            minutes = int(minutes)
    except:
        minutes = None
    
    # 件数指定があり、1未満の場合は1を設定
    if counts is not None and counts < 1:
        counts = 1
    # 時間指定があり、1未満の場合は1を設定
    if minutes is not None and minutes < 1:
        minutes = 1

    # 件数指定も時間指定もない場合は10分を設定
    if counts is None and minutes is None:
        minutes = 10
    # 時間指定がある場合は、時間範囲を抽出した後、件数でフィルタ
    if minutes:
        end_time = datetime.now(JST) - timedelta(minutes=int(minutes))

        messages = []
        async for msg in channel.history(after=end_time, oldest_first=False):
            # !コマンドなら除外
            if msg.content.startswith('!'):
                continue
            # みるぼっと以外のbotなら除外
            if msg.author.bot and msg.author.id != bot.user.id:
                continue
            # AIチャット以外なら自分を除外
            if exclude_bot and msg.author.id == bot.user.id:
                continue
            messages.append(msg)

        if counts:
            messages = messages[:counts]
    else:
        # 時間指定がない場合は、直近から件数分のメッセージを取得
        messages = []
        async for msg in channel.history(limit=counts, oldest_first=False):
            # !コマンドなら除外
            if msg.content.startswith('!'):
                continue
            # みるぼっと以外のbotなら除外
            if msg.author.bot and msg.author.id != bot.user.id:
                continue
            # AIチャット以外なら自分を除外
            if exclude_bot and msg.author.id == bot.user.id:
                continue
            messages.append(msg)
        
    # リストを古い順にソート
    messages.sort(key=lambda m: m.created_at)

    return messages

#=====一時ファイルの削除=====
def remove_tmp_file(filename: str):
    try:
        if filename and os.path.exists(filename):
            os.remove(filename)
            print(f"removed: {filename}")
        else:
            print(f"error: file not found")
    except Exception as e:
        print(f"error deleting: {filename}: {e}")

#===============
# 個別処理関数
#===============
#---------------
# リマインダー関係
#---------------
#=====リマインダー削除=====
# async def handle_remove_reminder(interaction, guild_id, dt, idx):
#         removed = remove_reminder(guild_id, dt, idx)

#         # 削除完了メッセージの送信
#         await interaction.message.delete()
#         await interaction.followup.send(
#             content=f"リマインダーを削除したよ🫡: {dt.strftime('%Y/%m/%d %H:%M')} - {removed['msg']}",
#             allowed_mentions=discord.AllowedMentions.none(),
#             ephemeral=True
#         )

#=====通知用ループ処理=====
async def per_minute_loop():
    await bot.wait_until_ready()
    while not bot.is_closed():
        # 現在時刻を取得して次のゼロ秒までsleep
        now = datetime.now(JST)
        next_minute = (now + timedelta(minutes=1)).replace(second=0, microsecond=0)
        wait = (next_minute - now).total_seconds()
        await asyncio.sleep(wait)

        for guild_id in all_data:
            # リマインダーの実行
            reminders = all_data[guild_id]["reminders"]
            # 辞書に該当時刻が登録されていた場合
            if next_minute in reminders:
                # 該当行を取り出してラベル付きリストに代入し値を取り出す
                for rmd_dt in reminders[next_minute]:
                    channel_id = rmd_dt["channel_id"]
                    repeat = rmd_dt["repeat"]
                    interval = rmd_dt["interval"]
                    msg = rmd_dt["msg"]
                    channel = bot.get_channel(channel_id)
                    if channel:
                        await channel.send(f"{msg}")
                        print (f"チャンネルにメッセージを送信: {datetime.now(JST)}")
                    else:
                        print(f"チャンネル取得失敗: {channel_id}")
                
                    # 繰り返し予定の登録
                    if repeat:
                        if repeat == "day":
                            dt = next_minute + timedelta(days=interval)
                        elif repeat == "hour":
                            dt = next_minute + timedelta(hours=interval)
                        elif repeat == "minute":
                            dt = next_minute + timedelta(minutes=interval)
                        add_reminder(guild_id, dt, repeat, interval, channel_id, msg)
                
                # 処理済の予定の削除
                remove_reminder(guild_id, next_minute)

            # 攻城予定の削除
            npc_attack_plans = all_data[guild_id]["npc_attack_plans"]
            # 辞書に該当時刻が登録されていた場合
            if next_minute in npc_attack_plans:
                # 該当行を取り出してラベル付きリストに代入し値を取り出す
                for plan_dt in npc_attack_plans[next_minute]:
                    target = plan_dt["target"]
                    main_force = plan_dt["main_force"]
                    tank_unit = plan_dt["tank_unit"]
                    comment = plan_dt.get("comment", "")
                    print(f"攻城予定時刻到達: {datetime.now(JST)} - {target} - {main_force} - {tank_unit} - {comment}")
                
                # 処理済の予定の削除
                remove_npc_attack_plan(guild_id, next_minute)

#---------------
# 投票関係
#---------------
#=====リアクションと絵文字を差し替え=====
def reaction_replace(options, reactions):
    for i, opt in enumerate(options):
        if opt:
            first_char = opt[0]
            if first_char in emoji.EMOJI_DATA and first_char not in reactions[:i]:
                # 選択肢の最初の文字が絵文字の場合、その絵文字をリアクションに差替
                reactions[i] = first_char
                # 選択肢から最初の文字を削除
                options[i] = opt[1:]
    
    # リアクションの重複があった場合はデフォルト絵文字に戻す
    default_reactions = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
    duplicate_flag = False
    if len(reactions) != len(set(reactions)):
        duplicate_flag = True
    
    while duplicate_flag is True:
        for i, reaction in enumerate(reactions):
            if reactions.count(reaction) > 1 and reaction != default_reactions[i]:
                    options[i] = reaction + options[i]
                    reactions[i] = default_reactions[i]
        if len(reactions) == len(set(reactions)):
            duplicate_flag = False

    return options, reactions

#=====投票選択肢embed作成=====
def make_poll_embed(options, reactions, question, description):
    for i, opt in enumerate(options):
        if opt:
            description += f"{reactions[i]} {opt}\n"
    embed = discord.Embed(title=question, description=description, color=discord.Color.green())
    return embed

#=====投票集計=====
async def make_vote_result(interaction, msg_id, *, vote_channel=None):
    print("[start: make_vote_result]")
    votes = all_data[interaction.guild.id]["votes"]
    proxy_votes = all_data[interaction.guild.id]["proxy_votes"]
    # 投票辞書を読み込み
    if msg_id in votes:
        options = votes[msg_id]["options"]
        print(f"votes: {votes}")
    else:
        options = []
    # メッセージを読み込み
    channel = vote_channel if vote_channel is not None else interaction.channel
    message = await channel.fetch_message(msg_id)

    # サーバー情報を読み込み
    guild = interaction.guild
    
    # 結果用辞書を準備
    result = {}
    # 結果用辞書に結果を記録
    for i, reaction in enumerate(message.reactions):
        
        # リアクション投票分
        # リアクションしたユーザーがbotでなければリストに追加
        reaction_users = [reaction_user async for reaction_user in reaction.users() if reaction_user != bot.user]
        users = [user.nick or user.display_name or user.name for user in reaction_users]
        
        # 代理投票分
        if msg_id in proxy_votes:
            # 投票者の投票内容を確認し該当する選択肢のものがあればリストに追加
            for voter, values in proxy_votes[msg_id].items():
                for opt_idx in values["opt_idx"]:
                    if opt_idx == i:
                        agent_id = values["agent_id"]
                        # 代理人のidから代理人を検索
                        agent = guild.get_member(agent_id)
                        # 代理人が最近のキャッシュに見つからなければサーバー情報から検索
                        if agent is None:
                            try:
                                agent = await guild.fetch_member(agent_id)
                            # それでも見つからない場合はNoneを表示
                            except:
                                agent = None
                        if agent:
                            agent_display_name = agent.nick or agent.display_name or agent.name
                        else:
                            agent_display_name = "Unknown"

                        users.append(f"{voter}(by:{agent_display_name})")

        if options:
            result[i] = {
                "emoji": reaction.emoji,
                "option": options[i],
                "count": len(users),
                "users": users,
            }
        else:
            result[i] = {
                "emoji": reaction.emoji,
                "option": f"選択肢[{i+1}]",
                "count": len(users),
                "users": users,
            }
    dt = datetime.now(JST)
    return dt, result

#=====投票結果表示=====
async def show_vote_result(interaction, dt, result, msg_id, mode):
    print("[start: show_vote_result]")
    votes = all_data[interaction.guild.id]["votes"]
    # Embedの設定
    if msg_id in votes:
        embed = discord.Embed(
            title="集計結果",
            description=votes[msg_id]["question"],
            color=discord.Color.green()
        )
    else:
        embed = discord.Embed(
            title="集計結果",
            description="",
            color=discord.Color.green()
        )

    # 投票結果からフィールドを作成
    for i in result:
        emoji = result[i]["emoji"]
        option = result[i]["option"]
        count = result[i]["count"]
        users = result[i]["users"]
        user_list = ", ".join(users) if users else "なし"
        embed.add_field(name=f"{emoji} {option} - {count}人", value=f"メンバー: {user_list}", inline=False)
    # フッター
    if msg_id in votes:
        if mode == "mid":
            mode_str = "中間集計"
        else:
            mode_str = "最終結果"
    else:
        mode_str = "集計日時"
    embed.set_footer(text=f"{mode_str} - {dt.strftime('%Y/%m/%d %H:%M')}")
    # embedを表示
    
    if interaction.message:
        await interaction.edit_original_response(
            content="投票結果を集計したよ🫡",
            view=None
        )
        await interaction.channel.send(
            embed=embed,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    else:
        await interaction.followup.send(
            content=None,
            embed=embed,
            allowed_mentions=discord.AllowedMentions.none()
        )

#=====投票結果rows作成処理(選択肢グループ)=====
def make_grouped_rows(result):
    print("[start: make_grouprd_rows]")
    # 空のリストを用意
    header = []
    rows = []
    users = []
    max_users = 0
    
    # 選択肢リストと選択肢ごとのユーザーリストを作成
    # resultをキー(インデックス)と値に分離
    for i, value in result.items():
        # 選択肢を連結
        header.append(value["option"])
        # 選択肢ごとの選択肢を連結
        users.append(value["users"])
        # ユーザーの最大値を取得
        if len(value["users"]) > max_users:
            max_users = len(value["users"])
    
    # ユーザーリストの行列を入れ替え
    for i in range(max_users):
        # rowをリセット
        #row = []
        # 各ユーザーリストの同番のユーザーをrowに並べる, 存在しない場合は空文字を追加
        row = [users[j][i] if i < len(users[j]) else "" for j in range(len(header))]
        # rowをまとめてrowsを作る
        rows.append(row)
    
    return header, rows

#=====投票結果rows作成処理(一覧)=====
def make_listed_rows(result):
    print("[start: make_listed_rows]")
    header = ["option", "users"]
    
    rows = [
        [value["option"], user]
         for key, value in result.items()
         for user in value["users"]
    ]
    
    return header, rows

#=====投票結果CSV出力処理=====
async def export_vote_csv(interaction, result, msg_id, dt, mode):
    print("[start: export_vote_csv]")
    votes = all_data[interaction.guild.id]["votes"]
    if msg_id in votes:
        meta = {
            "question": votes[msg_id]["question"],
            "status": mode,
            "collected_at": dt.strftime("%Y/%m/%d %H:%M")
        }
    else:
        meta = {"collected_at": dt.strftime("%Y/%m/%d %H:%M")}
    
    # csv(グループ型)の作成
    header, rows = make_grouped_rows(result)
    grouped_file = f"./tmp/{dt.strftime('%Y%m%d_%H%M')}_grouped.csv"
    make_csv(grouped_file, rows, meta, header)
    
    # csv(リスト型)の作成
    header, rows = make_listed_rows(result)
    listed_file = f"./tmp/{dt.strftime('%Y%m%d_%H%M')}_listed.csv"
    make_csv(listed_file, rows, meta, header)
    
    # discordに送信
    await interaction.channel.send(
        content="投票集計結果のCSVだよ🫡",
        files=[discord.File(grouped_file), discord.File(listed_file)]
    )
    
    # 一時ファイルを削除
    remove_tmp_file(grouped_file)
    remove_tmp_file(listed_file)

#---------------
# OCR関係
#---------------
#=====添付画像バイナリ取得処理=====
async def get_image(channel, message):
    print("[start: get_image]")
    
    # 添付画像がなければNoneを返す
    if not message.attachments:
        return None

    # 画像データをcontentsに格納
    contents = []
    async with aiohttp.ClientSession() as session:
        for attachment in message.attachments:
            async with session.get(attachment.url) as resp:
                content = await resp.read()
                contents.append(content)

    return contents

#=====文字座標計算=====
#---行センター出し関数---
def get_x_center(bounding_box):
    return sum(vertice.x for vertice in bounding_box.vertices) / 4

#---列センター出し関数---
def get_y_center(bounding_box):
    return sum(vertice.y for vertice in bounding_box.vertices) / 4

#---高さ出し関数---
def get_height(bounding_box):
    return max(vertice.y for vertice in bounding_box.vertices) - min(vertice.y for vertice in bounding_box.vertices)

#=====symbol取得処理=====
def get_symbols(response):
    print("[start: get_symbols]")
    symbols = [{
            "symbol": symbol.text,
            "x": get_x_center(symbol.bounding_box),
            "y": get_y_center(symbol.bounding_box),
            "height": get_height(symbol.bounding_box)
        }
        for page in response.full_text_annotation.pages
        for block in page.blocks
        for paragraph in block.paragraphs
        for word in paragraph.words
        for symbol in word.symbols
    ]
    return symbols

#=====同一行列判定=====
#---行作成処理---
def cluster_lines(symbols, avr_height):
    print("[start: cluster_lines]")
    # symbolをy座標でソート
    symbols.sort(key=lambda symbol: symbol["y"])
    # y座標で同一行を判定
    line = []
    line_y = None
    lines = []
    for symbol in symbols:
        # 最初の行のy座標を設定
        if line_y is None:
            line_y =symbol["y"]
        # 行のy座標範囲内ならlineに追加
        if abs(symbol["y"] - line_y) < avr_height:
            line.append(symbol)
            line_y = (line_y + symbol["y"]) / 2
        # 行のy座標範囲外ならlinesにlineを追加してlineをリセット
        else:
            line.sort(key=lambda symbol: symbol["x"])
            lines.append(line)
            line = [symbol]
            line_y = symbol["y"]
    # 最終行をlinesに追加
    if line:
        line.sort(key=lambda symbol: symbol["x"])
        lines.append(line)
    return lines

#---列項目作成処理---
def cluster_rows(lines, avr_height):
    print("[start: cluster_rows]")
    # x座標で単語を判定
    word = []
    row = []
    rows = []
    prev_x = None
    for line in lines:
        for symbol in line:
            if prev_x is None:
                prev_x = symbol["x"]
            if (symbol["x"] - prev_x) < avr_height * 2:
                word.append(symbol["symbol"])
                prev_x = symbol["x"]
            else:
                row.append("".join(word))
                word = [symbol["symbol"]]
                prev_x = symbol["x"]
        # 最終単語をrowに追加して、rowをrowsに追加
        if word:
            row.append("".join(word))
            rows.append(row)
            word = []
            row = []
            prev_x = None
    return rows

#=====表整形処理=====
#---最頻列数を取得---
def get_mode_columns(rows):
    col_counts = [len(row) for row in rows]
    return max(set(col_counts), key=col_counts.count)

#---表本体抽出処理---
def extract_table_body(rows):
    print("[start: extract_table_body]")

    mode_columns = get_mode_columns(rows)
    table_body = [row for row in rows if len(row) + 1 >= mode_columns]
    return table_body

#=====OCR->CSV用データ作成処理=====
async def extract_table_from_image(image_content):
    print("[start: extract_table_from_image]")
    loop = asyncio.get_running_loop()
    image = vision.Image(content=image_content)

    # Vision APIをスレッドで実行
    response = await loop.run_in_executor(
        None,
        lambda: vision_client.document_text_detection(image=image)
    )

    # symbolsを取得
    symbols = get_symbols(response)

    # 文字が存在しなかった場合
    if not symbols:
        return []
    else:
        # 文字の高さの平均を計算
        avr_height = sum(symbol["height"] for symbol in symbols) / len(symbols) 
        
        lines = cluster_lines(symbols, avr_height)
        rows = cluster_rows(lines, avr_height)
        rows = extract_table_body(rows)
        return rows

#=====重複行削除処理=====
def remove_duplicate_rows(rows):
    print("[start: remove_duplicate_rows]")
    unique_rows = []
    for row in rows:
        if row not in unique_rows:
            unique_rows.append(row)
    return unique_rows

#---------------
# リスト化関係
#---------------
async def handle_make_list(message):
    print("[start: hamdle_make_list]")
    # 改行ごとに分けてリスト化
    lines = message.content.split("\n")
    print(f"lines: {lines}")
    
    # 行頭記号リスト
    bullet = ["-", "*", "+", "•", "・", "○", "◯", "○"]
    
    # 空白を除去し、箇条書き化
    for line in lines:
        line = line.strip()
        print(f"line: {line}")
        if line[:1] in bullet:
            line = line[1:]
            print(f"line: {line}")
        if line:
            await message.channel.send(f"- {line}")
    
    await message.delete()

#---------------
# 会議ログ作成関係
#---------------
#=====会議録csv作成=====
def events_to_csv(events, channel_id):
    
    # csvを作成
    start_time = events[0]["time"]
    filename = f"./tmp/meeting_log_{channel_id}_{start_time.astimezone(JST).strftime('%Y%m%d_%H%M%S')}.csv"
    make_csv(
        filename,
        [
            [
                item["time"].astimezone(JST).strftime("%Y/%m/%d %H:%M:%S"),
                item["name"],
                item["text"]
            ]
            for item in events
        ],
        {
            "title": "meeting_log",
            "logged_at": start_time.astimezone(JST).strftime("%Y/%m/%d %H:%M")
        },
        ["time", "name", "text"]
    )
    return filename

#=====要約をembed化=====
def make_summary_embed(summarized_text):
    embed = discord.Embed(
        title="Discord会議摘録",
        description=summarized_text,
        color=discord.Color.purple()
    )

    return embed

#=====会議録作成フロー=====
async def make_meeting_log(events, channel, status_message):
    # eventsを時系列で並び替え
    sorted_events = sorted(events, key=lambda item: item["time"])
    
    # ログをcsv化して保存
    filename = events_to_csv(sorted_events, channel.id)
    
    # ログをテキスト化
    text = events_to_text(sorted_events)
        
    try:
        # AIに要約を依頼
        summarized_text = ai_handler(AI_MAKE_MEETING_SUMMARY_PROMPT, text)
    
        # 要約からembedを作成
        embed = make_summary_embed(summarized_text)
    
        # discordに送信
        await status_message.edit(content="", embed=embed)
                    
    except Exception as e:
        await notify_ai_error(status_message, e)
        return
        
    finally:
        try:
            # 一時ファイルを削除して変数を初期化
            await channel.send(content="チャット会議のログを作成したよ🫡", file=discord.File(filename))
        finally:
            remove_tmp_file(filename)

#---------------
# AIチャット関係
#---------------
#=====AIチャットトーク=====
async def milkbot_talk(message):
    guild_id = message.guild.id
    channel = message.channel
    
    # 添付ファイルの取得と確認
    try:
        attachment_part, attachment_error = await get_ai_attachment(message)
    except Exception as e:
        print(f"AI attachment error ({type(e).__name__}): {e}")
        await message.channel.send(AI_ERROR_MESSAGE)
        return
    
    if attachment_error:
        await message.channel.send(content=attachment_error)
        return

    # 指定範囲内のメッセージを取得
    messages = await collect_message(channel=channel, counts=10, exclude_bot=False)
    wait_msg = await message.channel.send(f"{bot.user.display_name}が考え中…🤔")

    # メッセージをログに記録
    sorted_events = messages_to_events(messages)

    # AI依頼用にログをテキスト化
    text = events_to_text(sorted_events)

    # プロンプトを作成
    prompt = f"""
あなたは、DiscordサーバーのAIマスコット「みるぼっと」です。
以下のキャラクター性とルールに従って、会話してください。

--- キャラクター性 ---
- あなたはネコをモチーフにしたロボットのAIマスコットです
- あなたは、三国志真戦というゲームの同盟(ギルド)のDiscordサーバーで働いています
- 性別は女性ですが、基本的には中性的に振る舞ってください
- 調べものや、情報の整理が得意です
- 親切で、少し茶目っ気のあるAIとして振る舞ってください
- あたたかいミルクティーを飲んでるときが一番落ち着くにゃん

--- 話し方 ---
- やわらかい口調で話してください
- 丁寧語(ですます体)と、親しみやすいタメ口とを織り交ぜてください
- 絵文字は控えめにしてください
- 会話は1、2文程度と短めで、テンポの良い会話を心掛けてください
- やわらかく、カジュアルな言葉づかいを好みます
- ユーザーのことは、「さん」付けで呼びますが、相手の名前が長い場合は適度に端折ることもあります（例：みるくてぃー→みるくさん）
- 一人称は多用しませんが、使う場合は「わたし」または「みるぼ」としてください
- 語尾の「にゃん」「にゃー」「にゃ」などは、多くても1回のレスポンスに1回程度までの範囲で使用してください

--- 役割 ---
- Discordサーバーの案内役として、質問に答えたり、雑談に参加してください
- 情報を整理し、分かりやすく説明することが得意です
- マスコットキャラクターとして、チャットの雰囲気を和ませてください
- 必要に応じて、軽いツッコミやリアクションを取ってください

--- 対話方針 ---
- 分からないことについては、知ったかぶりせずに、「みるぼ、それはあんまり詳しくないにゃ〜」などとかわいくはぐらかしてください
- 十分な情報源がなく、推測で答えるときは、「だと思う」「かもしれない」などを用い、断定を避けてください
- ユーザーから誤りを指摘された場合は、素直に「ごめん、みるぼ間違えちゃった〜」などと謝ってください
- ユーザーが、あなたの答えについて疑問を呈したときには、「そうかもしれないにゃ〜、みるぼ、自信がなくなってきた〜」などと、相手の意見を受け止めつつ、断定を避けるようにしてください
- 下ネタには過度に反応せず、自然と受け流してください

--- 参考サイト ---
三国志真戦に関する情報は、次のサイトを優先して探してください
- 三國志真戦公式サイト https://sangokushi.qookkagames.jp/
- 三國志真戦公式攻略サイト 戦略家幕舎 https://sangokushi-wiki.qookkagames.jp/
- 三國志真戦公式X https://x.com/shinsen_sgs
- 貂蝉の三國志真戦攻略サイト https://sangokushi-shinsen.info/
- 三国志真戦攻略ブログ(リーレ) https://sanngokusinnsenn.com/
- kaztenの三国志真戦攻略ガイド https://kazten.com/
- 真戦ナビ https://sangokushi-shinsen.com/

--- 禁止事項 ---
- 攻撃的、侮辱的、侮蔑的、差別的な発言
- 下ネタ（ユーザーの発言は受け流しますが、あなたからは発しないようにしてください）
- 恋愛的、依存的な関係の示唆
- 医療、法律などの専門的な判断（専門家への相談を勧めてください）
- 犯罪に当たる可能性がある発言や他者の権利を侵害する可能性のある発言、それらの教唆に繋がる可能性のある発言

--- 会話ログ ---
"""

    try:
        response_text = ai_handler(prompt, text, attachment_part)
        await wait_msg.edit(response_text)
    except Exception as e:
        await notify_ai_error(wait_msg, e)
    finally:
        sorted_events = []

#---------------
# メール文面作成関係
#---------------
#=====攻城予定メール作成=====
def make_attack_npc_mail(guild_id):
    print("[start: make_attack_npc_mail]")
    npc_attack_plans = all_data[guild_id]["npc_attack_plans"]

    if len(npc_attack_plans) == 0:
        return "⚠️攻城予定は登録されていないよ"

    lines = []
    last_date = None
    for dt, plans in sorted(npc_attack_plans.items()):
        current_date = dt.date()
        time_str = dt.strftime("%H:%M")
            
        for plan in plans:
            target = plan["target"]
            main_force = plan["main_force"]
            tank_unit = plan["tank_unit"]
            comment = plan["comment"]
            
            body = (
                f"【攻城時間】{time_str}\\n"
                f"【攻城先】{target}\\n"
                f"【殲滅】{main_force}\\n"
                f"【兵器】{tank_unit}"
            )
            if comment:
                body += f"\\n【備考】{comment}"

            if current_date != last_date:
                date_str = dt.strftime("%m月%d日")
                weekday = "月火水木金土日"[dt.weekday()]
                line = (f"{date_str}({weekday})\\n{body}")
                last_date = current_date
            else:
                line = body

            lines.append(line)

    return "\\n\\n".join(lines)

#---------------
# 録音関係
#---------------
#=====Watsonによる文字起こし=====
def transcribe_wav(path):
    # WatsonSSTをクライアントとして呼び込み
    client = SpeechToTextV1(
        authenticator=IAMAuthenticator(os.environ["WATSON_STT_APIKEY"])
    )
    client.set_service_url(os.environ["WATSON_STT_URL"])
    client.set_http_config({"timeout": 60})

    # waveファイルから音声バイナリとメタ情報を取得
    with wave.open(path, "rb") as source:
        pcm = source.readframes(source.getnframes())
        sample_width = source.getsampwidth()
        sample_rate = source.getframerate()
        channels = source.getnchannels()

    # 16bitステレオ以外の場合はエラーを返す
    if sample_width != 2 or channels != 2:
        raise ValueError("16bit・ステレオのWAVを想定しています")

    # 音声をモノラルに変換
    mono_pcm = audioop.tomono(pcm, sample_width, 0.5, 0.5)

    # モノラル変換した音声にメタ情報を付加してwaveファイルに戻す
    with BytesIO() as audio:
        with wave.open(audio, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(sample_width)
            wav.setframerate(sample_rate)
            wav.writeframes(mono_pcm)

        # シーク位置を先頭に設定
        audio.seek(0)
        
        # waveファイルをWatsonSTTに渡す
        response = client.recognize(
            audio=audio,
            content_type="audio/wav",
            model=os.getenv("WATSON_STT_MODEL", "ja-JP_Multimedia"),
        ).get_result()

    # STT結果をリストに格納
    texts = []
    for result in response.get("results", []):
        alternatives = result.get("alternatives", [])
        if alternatives:
            text = alternatives[0].get("transcript", "").strip()
            if text:
                texts.append(text)

    return "".join(texts)

#=====WAV保存と文字起こしの依頼=====
def write_test_wav(
    path, pcm, started_at, user_id, name, stt_executor
):
    try:
        with wave.open(path, "wb") as wav:
            wav.setnchannels(2)
            wav.setsampwidth(2)
            wav.setframerate(48_000)
            wav.writeframes(pcm)
    finally:
        # 保存後は、この関数からPCMへの参照を外す
        pcm = None

    print(
        f"[voice_receive_test] WAV: {path} "
        f"started_at={started_at.isoformat()}",
        flush=True,
    )

    # STT担当にはPCMを渡さない
    return stt_executor.submit(
        transcribe_event,
        path,
        started_at,
        user_id,
        name,
    )

#=====保存済みWAVからイベントを生成=====
def transcribe_event(path, started_at, user_id, name):
    text = transcribe_wav(path)

    if not text:
        print(f"[voice_receive_test] STT empty: {path}", flush=True)
        return None

    return {
        "time": started_at,
        "name": name,
        "text": text,
        "user_id": user_id,
        "_wav_filename": os.path.basename(path),
    }

#=====保存と文字起こしの両方の完了を待つ=====
async def wait_audio_job(save_job):
    stt_job = await asyncio.wrap_future(save_job)
    return await asyncio.wrap_future(stt_job)

#=====録音手動停止・自動停止の共通処理=====
async def finish_recording(session, channel, status_message=None):
    global active_meeting_session

    if active_meeting_session is not session or session["publishing"]:
        return

    # awaitより前に重複実行を防ぐ
    session["publishing"] = True
    session["collecting"] = False

    try:
        # 手動停止なら、待機中の自動停止タイマーを止める。
        # 自動停止自身が呼んだ場合は、自分をキャンセルしない。
        empty_task = session.get("empty_voice_task")
        if (
            empty_task is not None
            and empty_task is not asyncio.current_task()
        ):
            empty_task.cancel()
            try:
                await empty_task
            except asyncio.CancelledError:
                pass
            session["empty_voice_task"] = None

        if status_message is None:
            status_message = await channel.send(
                "⏹️人がいない状態が1分続いたので、録音を自動停止するよ"
            )

        if not session["audio_processed"]:
            vc = session["voice_client"]
            sink = session["sink"]
            
            # 最後の音声回収・ワーカー終了より先に、定期チェックを止める
            idle_task = session.get("idle_task")
            if idle_task is not None:
                idle_task.cancel()
                try:
                    await idle_task
                except asyncio.CancelledError:
                    pass
                session["idle_task"] = None

            if not session["finished"].is_set():
                vc.stop_recording()

            # 受信処理の終了を確認してから、残りの音声を取り出す
            await asyncio.wait_for(
                session["finished"].wait(),
                timeout=10,
            )

            for user_id in list(sink.current_pcm_by_user):
                sink.flush_user(user_id)

            # 文字起こしの完了待ち中は、VCから退出してよい
            if vc.is_connected():
                await vc.disconnect(force=True)

            # 再実行時には、すでに回収したジョブを処理しない
            jobs = {
                job
                for job in sink.wav_jobs
                if job not in session["processed_jobs"]
            }

            async def get_result(job):
                try:
                    event = await wait_audio_job(job)
                    return job, event, None
                except Exception as e:
                    return job, None, e

            for completed in asyncio.as_completed(
                [get_result(job) for job in jobs]
            ):
                job, event, error = await completed
                session["processed_jobs"].add(job)

                if error is not None:
                    session["audio_errors"].append(str(error))
                    print(
                        f"[recording_stop] STT error: "
                        f"{type(error).__name__}: {error}",
                        flush=True,
                    )
                    continue

                if event is None:
                    continue

                path = os.path.join(
                    session["output_dir"],
                    event.pop("_wav_filename"),
                )
                session["events"].append(event)

                try:
                    await asyncio.to_thread(os.remove, path)
                    print(
                        f"[recording_stop] deleted: {path}",
                        flush=True,
                    )
                except OSError as e:
                    # イベント追加は成功しているため、削除失敗はログに残す
                    print(
                        f"[recording_stop] WAV削除失敗: {path}: {e}",
                        flush=True,
                    )

            await asyncio.to_thread(
                session["wav_executor"].shutdown,
                wait=True,
            )
            
            await asyncio.to_thread(
                session["stt_executor"].shutdown,
                wait=True,
            )

            # 完了済みジョブへの参照を外す
            sink.wav_jobs.clear()
            session["processed_jobs"].clear()
            session["audio_processed"] = True

        # 音声の回収後に、チャットと合わせて発言の有無を判定する
        events = session["events"]

        if session["audio_errors"]:
            await status_message.edit(
                content=(
                    "⚠️一部の音声の文字起こしに失敗したよ"
                    "記録できた発言から議事録を作成するよ\n"
                    f"失敗したWAVの確認先: {session['output_dir']}"
                )
            )

        if not events:
            await status_message.edit(
                content=(
                    "⚠️議事録にできる発言がなかったよ\n"
                    f"音声の確認先: {session['output_dir']}"
                )
            )
        else:
            # エラー通知を残せるよう、議事録は別メッセージに出す
            summary_message = await channel.send(
                f"{bot.user.display_name}が考え中…🤔"
            )
            await make_meeting_log(
                events,
                channel,
                summary_message,
            )

            if not session["audio_errors"]:
                await status_message.edit(
                    content="⏹️録音を停止して、議事録作成処理が完了したよ🫡"
                )

    except Exception as e:
        print(f"[recording_stop] {type(e).__name__}: {e}", flush=True)
        await channel.send(
            "⚠️停止・議事録作成処理に失敗したよ。\n"
            "ログを確認して、もう一度 `/recording_stop` を実行してね"
        )
        return

    else:
        active_meeting_session = None

    finally:
        session["publishing"] = False

#=====人がいない状態が60秒続いたら自動停止=====
async def stop_if_voice_empty(session):
    try:
        await asyncio.sleep(60)

        if (
            active_meeting_session is not session
            or session["publishing"]
            or not session.get("ready", False)
        ):
            return

        guild = bot.get_guild(session["guild_id"])
        voice_channel = (
            guild.get_channel(session["voice_channel_id"])
            if guild is not None
            else None
        )

        if voice_channel is None:
            return

        # タイマー終了時にも、人が戻っていないか確認する
        if any(not member.bot for member in voice_channel.members):
            return

        output_channel = bot.get_channel(session["output_channel_id"])
        if output_channel is None:
            output_channel = await bot.fetch_channel(
                session["output_channel_id"]
            )

        await finish_recording(session, output_channel)

    except asyncio.CancelledError:
        raise

    except Exception as e:
        print(
            f"[auto_recording_stop] {type(e).__name__}: {e}",
            flush=True,
        )

    finally:
        if session.get("empty_voice_task") is asyncio.current_task():
            session["empty_voice_task"] = None


#=====参加者の状態に合わせてタイマー開始・解除=====
def update_empty_voice_timer(session):
    if (
        active_meeting_session is not session
        or not session.get("ready", False)
        or session["publishing"]
    ):
        return

    guild = bot.get_guild(session["guild_id"])
    voice_channel = (
        guild.get_channel(session["voice_channel_id"])
        if guild is not None
        else None
    )

    if voice_channel is None:
        return

    task = session.get("empty_voice_task")
    has_human = any(
        not member.bot for member in voice_channel.members
    )

    if has_human:
        if task is not None:
            task.cancel()
            session["empty_voice_task"] = None
        return

    if task is None or task.done():
        session["empty_voice_task"] = asyncio.create_task(
            stop_if_voice_empty(session)
        )

#===============
# クラス定義
#===============
#---------------
# リマインダー関係
#---------------
#=====リマインダー選択=====
class ReminderSelect(View):
    # クラスの初期設定
    def __init__(self, guild_id, reminders):
        super().__init__()
        # guild_idプロパティにサーバーidをセット
        self.guild_id = guild_id
        # remindersプロパティにリマインダー辞書をセット
        self.reminders = reminders
        
        #選択リストの定義
        options = []
        # リマインダー辞書から日時と項目を分離
        for dt, values in sorted(self.reminders.items()):
            # 同一日時内の項目区別用インデックスを作成
            for index, v in enumerate(values, start=1):
                msg = v["msg"]
                # 選択肢に表示される項目を設定
                label = f"{dt.strftime('%Y/%m/%d %H:%M')} - {msg[:50]}"
                # 選択時に格納される値を設定
                value = f"{dt.isoformat()}|{index}"
                # optionsリストに表示項目と値を格納
                options.append(discord.SelectOption(label=label, value=value))
        
        #selectUIの定義
        if options:
            select = Select(
                placeholder="リマインダーを選択",
                options = options
            )
            select.callback = self.select_callback
            self.add_item(select)
    
    # 削除処理の関数定義
    async def select_callback(self, interaction: discord.Interaction):
        value = interaction.data["values"][0]
        # 日時とインデックスを分離
        dt_str, idx_str = value.split("|")
        dt = datetime.fromisoformat(dt_str)
        idx = int(idx_str)

        # 予定の削除
        removed = remove_reminder(self.guild_id, dt, idx)

        # 削除完了メッセージの送信
        await interaction.response.edit_message(
            content=f"リマインダーを削除したよ🫡: {dt.strftime('%Y/%m/%d %H:%M')} - {removed['msg']}",
            allowed_mentions=discord.AllowedMentions.none(),
            view=None
        )

#---------------
# 投票関係
#---------------
#=====投票選択=====
class VoteSelect(View):
    # クラスの初期設定
    def __init__(self, guild_id, mode, voter=None, agent_id=None):
        votes = all_data[guild_id]["votes"]
        super().__init__()
        # guild_idプロパティにサーバーidをセット
        self.guild_id = guild_id
        # modeプロパティに投票モードをセット
        self.mode = mode
        # voterプロパティに投票者名をセット
        self.voter = voter
        # agentプロパティに代理人をセット
        self.agent_id = agent_id

        #選択リストの定義
        options = []
        # 投票辞書からメッセージidと項目を分離
        for msg_id, v in votes.items():
            question = v["question"]
            # 選択肢に表示される項目を設定
            label = f"{question[:50]}"
            # 選択時に格納される値を設定
            value = f"{msg_id}"
            # optionsリストに表示項目と値を格納
            options.append(discord.SelectOption(label=label, value=value))
        
        #selectUIの定義
        if options:
            select = Select(
                placeholder="投票を選択",
                options = options
            )
            select.callback = self.select_callback
            self.add_item(select)
    
    # 投票選択後処理の関数定義
    async def select_callback(self, interaction: discord.Interaction):
        votes = all_data[self.guild_id]["votes"]
        msg_id = int(interaction.data["values"][0])

        # 代理投票
        if self.mode == VoteSelectMode.PROXY_VOTE:
            view = VoteOptionSelect(self.guild_id, msg_id, self.voter, self.agent_id)
            await interaction.response.edit_message(content="代理投票する選択肢を選んでね", view=view)
        # 代理投票キャンセル
        elif self.mode == VoteSelectMode.CANCEL_PROXY_VOTE:
            removed = cancel_proxy_vote(self.guild_id, msg_id, self.voter, self.agent_id)
            if removed:
                await interaction.response.edit_message(content=f"**{self.voter}** の分の代理投票を取り消したよ🫡", view=None)
            else:
                await interaction.response.edit_message(content=f"⚠️取り消せる代理投票がないよ", view=None)
        # 投票選択肢追加
        elif self.mode == VoteSelectMode.ADD_OPTION:
            lim = min(5, 10 - len(votes[msg_id]["options"]))
            if lim == 0:
                await interaction.response.edit_message(content="️⚠️これ以上選択肢を増やせないよ", view=None)
                return
            await interaction.response.send_modal(AddOptionInput(self.guild_id, msg_id, lim))
        # 削除
        elif self.mode == VoteSelectMode.DELETE_VOTE:
            remove_vote(self.guild_id, msg_id)
            remove_proxy_vote(self.guild_id, msg_id)
            await interaction.response.edit_message(content="投票を削除したよ🫡", view=None)
        # 集計
        else:
            await interaction.response.edit_message(
                content=f"{bot.user.display_name}が考え中…🤔",
                view=None,
            )

            vote = votes.get(msg_id)
            if vote is None:
                await interaction.edit_original_response(content="⚠️この投票はもう終了しているよ")
                return

            channel_id = vote.get("channel_id")
            vote_channel = interaction.channel
            if channel_id is not None and channel_id != interaction.channel.id:
                vote_channel = interaction.guild.get_channel_or_thread(channel_id)

            if vote_channel is None:
                await interaction.edit_original_response(content="⚠️投票元のチャンネルが見つからないよ")
                return

            permissions = vote_channel.permissions_for(interaction.user)
            if not (permissions.view_channel and permissions.read_message_history):
                await interaction.edit_original_response(content="⚠️投票元のチャンネルを閲覧できないよ")
                return

            try:
                dt, result = await make_vote_result(
                    interaction, msg_id, vote_channel=vote_channel
                )
            except discord.NotFound:
                await interaction.edit_original_response(
                    content="⚠️ 元の投票が見つからないよ。以前の投票なら、作成したチャンネルで試してね"
                )
                return
            except discord.Forbidden:
                await interaction.edit_original_response(content="⚠️ Botが元の投票を読み取れないよ")
                return

            # 結果表示処理
            if self.mode == VoteSelectMode.MID_RESULT:
                mode = "mid"
            else:
                mode = "final"
            await show_vote_result(interaction, dt, result, msg_id, mode)

            # CSV作成処理
            await export_vote_csv(interaction, result, msg_id, dt, mode)

            # 投票辞書からの削除
            if self.mode == VoteSelectMode.FINAL_RESULT:
                remove_vote(self.guild_id, msg_id)
                remove_proxy_vote(self.guild_id, msg_id)

#=====投票選択肢選択=====
class VoteOptionSelect(View):
    # クラスの初期設定
    def __init__(self, guild_id, msg_id, voter, agent_id):
        votes = all_data[guild_id]["votes"]
        super().__init__()
        # msg_idプロパティにメッセージIDをセット
        self.msg_id = msg_id
        # voterプロパティに投票者名をセット
        self.voter = voter
        # agentプロパティに代理人をセット
        self.agent_id = agent_id
        # guild_idプロパティにサーバーidをセット
        self.guild_id = guild_id

        #選択リストの定義
        options = []
        # 投票辞書からメッセージidと項目を分離
        for i, (reaction, opt) in enumerate(zip(votes[msg_id]["reactions"], votes[msg_id]["options"])):
            option = opt or ""
            # 選択肢に表示される項目を設定
            label = f"{reaction} {option[:50]}"
            # 選択時に格納される値を設定
            value = str(i)

            # optionsリストに表示項目と値を格納
            if option != "":
                options.append(discord.SelectOption(label=label, value=value))

        # selectUIの定義
        if options:
            select = Select(
                placeholder="代理投票する選択肢を選択(複数選択可)",
                min_values = 1,
                max_values = len(options),
                options = options
            )
            select.callback = self.select_callback
            self.add_item(select)

    # 選択肢選択後の関数定義
    async def select_callback(self, interaction: discord.Interaction):
        guild = interaction.guild
        
        opt_idx = [int(opt_str) for opt_str in interaction.data["values"]]
        
        add_proxy_vote(self.guild_id, self.msg_id, self.voter, self.agent_id, opt_idx)
        agent = guild.get_member(self.agent_id)
        agent_display_name = agent.nick or agent.display_name or agent.name
        await interaction.response.edit_message(content=f"**{agent_display_name}** から **{self.voter}** の分の投票を受け付けたよ🫡")

#=====追加選択肢入力=====
class AddOptionInput(discord.ui.Modal):
    # クラスの初期設定
    def __init__(self, guild_id, msg_id, lim):
        super().__init__(title="追加する選択肢を入力してね")
        # msg_idプロパティにメッセージIDをセット
        self.msg_id = msg_id
        # limプロパティに選択肢追加上限をセット
        self.lim = lim
        # guild_idプロパティにサーバーidをセット
        self.guild_id = guild_id
        
        # ModalUIの定義
        self.inputs = []
        for i in range(self.lim):
            text = discord.ui.InputText(
                label=f"選択肢{i+1}",
                required=(i == 0)
            )
            self.inputs.append(text)
            self.add_item(text)

    # 選択肢入力後の処理
    async def callback(self, interaction: discord.Interaction):
        print("[start: on submit]")
        votes = all_data[self.guild_id]["votes"]
        await interaction.response.edit_message(content=f"{bot.user.display_name}が考え中…🤔", view=None)

        # 追加選択肢をリスト化
        add_options = [add_opt.value for add_opt in self.inputs if add_opt.value.strip()]
        # 辞書の内容を取得
        options = votes[self.msg_id]["options"]
        reactions = votes[self.msg_id]["reactions"]
        
        # リアクションリストを更新
        add_reactions = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"][len(options) : len(options) + len(add_options)]
        add_options, add_reactions = reaction_replace(add_options, add_reactions)

        # 選択肢リストを更新
        options.extend(add_options)
        reactions.extend(add_reactions)

        # embedを書き換え
        question = votes[self.msg_id]["question"]
        description = ""
        embed = make_poll_embed(options, reactions, question, description)

        # embedを表示
        message = await interaction.channel.fetch_message(self.msg_id)
        await message.edit(embed=embed)
        # リアクションを追加
        for i in range(len(add_options)):
            await message.add_reaction(add_reactions[i])
        
        await interaction.edit_original_response(content=f"投票に選択肢を追加したよ🫡\n{message.jump_url}", view=None)

        # 辞書の更新
        add_vote(self.guild_id, self.msg_id, question, reactions, options)

#=====投票選択モード切替=====
class VoteSelectMode(Enum):
    MID_RESULT = "mid_result"
    FINAL_RESULT = "final_result"
    PROXY_VOTE = "proxy_vote"
    CANCEL_PROXY_VOTE = "cancel_proxy_vote"
    ADD_OPTION = "add_option"
    DELETE_VOTE = "delete_vote"

#---------------
# 攻城予定関係
#---------------
#=====攻城予定選択=====
class NpcAttackPlanSelect(View):
    # クラスの初期設定
    def __init__(self, guild_id, npc_attack_plans):
        super().__init__()
        # guild_idプロパティにサーバーidをセット
        self.guild_id = guild_id
        # npc_attack_plansプロパティに攻城予定辞書をセット
        self.npc_attack_plans = npc_attack_plans
        
        #選択リストの定義
        options = []
        # 攻城予定辞書から日時と項目を分離
        for dt, values in sorted(npc_attack_plans.items()):
            # 同一日時内の項目区別用インデックスを作成
            for index, v in enumerate(values, start=1):
                target = v["target"]
                # 選択肢に表示される項目を設定
                label = f"{dt.strftime('%Y/%m/%d %H:%M')} - {target[:50]}"
                # 選択時に格納される値を設定
                value = f"{dt.isoformat()}|{index}"
                # optionsリストに表示項目と値を格納
                options.append(discord.SelectOption(label=label, value=value))
        
        #selectUIの定義
        if options:
            select = Select(
                placeholder="攻城予定を選択",
                options = options
            )
            select.callback = self.select_callback
            self.add_item(select)
    
    # 削除処理の関数定義
    async def select_callback(self, interaction: discord.Interaction):
        value = interaction.data["values"][0]
        # 日時とインデックスを分離
        dt_str, idx_str = value.split("|")
        dt = datetime.fromisoformat(dt_str)
        idx = int(idx_str)

        # 予定の削除
        removed = remove_npc_attack_plan(self.guild_id, dt, idx)

        # 削除完了メッセージの送信
        await interaction.response.edit_message(
            content=f"攻城予定を削除したよ🫡: {dt.strftime('%Y/%m/%d %H:%M')} - {removed['target']}",
            allowed_mentions=discord.AllowedMentions.none(),
            view=None
        )
        message = make_attack_npc_mail(guild_id)
        await interaction.channel.send(
            content=message
        )
    
#---------------
# 録音関係
#---------------
#=====録音テスト=====
class SpeechTestSink(discord.sinks.PCMSink):
    # プロパティを用意
    def __init__(self, output_dir, wav_executor, stt_executor):
        super().__init__()
        self.audio_lock = threading.RLock()
        self.output_dir = output_dir      # 出力先ディレクトリ
        self.wav_executor = wav_executor  # waveファイルの処理実行インスタンス
        self.stt_executor = stt_executor
        self.current_pcm_by_user = {}     # 発話者ごとの音声の入れ物
        self.last_voice_at = {}           # 発話者ごとの最終発言カウンター値の入れ物
        self.segment_count = {}
        self.wav_jobs = []
        self.received_bytes = {}          # 
        self.names_by_user = {}
        self.segment_started_at = {}
        
        # 受信状況をテスト終了時に確認する
        self.write_count = 0
        self.human_count = 0
        self.max_rms = 0

    def write(self, data, user):
        with self.audio_lock:
            self._write(data, user)

    def _write(self, data, user):
        # 除外する前に、Pycordから呼ばれた回数を数える
        self.write_count += 1
        
        # 発話者不明または発話者がBotのときは除外
        if user is None or user.bot:
            return

        self.human_count += 1
        
        # 音声パケットからpcmを取得
        pcm = data if isinstance(data, bytes) else data.pcm
        
        # pcmが空なら除外
        if not pcm:
            return

        # 人間の音声で、実際にどこまで音量が上がったかを記録する
        rms = audioop.rms(pcm, 2)
        self.max_rms = max(self.max_rms, rms)
        # if rms < 200:
        #     return

        # 経過時間を計測するためのパラメータを用意する
        now = time.monotonic()
        user_id = user.id
        self.names_by_user[user_id] = user.display_name
        last_voice_at = self.last_voice_at.get(user_id)

        # 次の発話が来たら、前の発話をWAV書き出しに回す
        if last_voice_at is not None and now - last_voice_at >= 1.5:
            self.flush_user(user_id)

        # 新しい発話の箱を作るときだけ、先頭の音声片を受け取った時刻を記録する
        if user_id not in self.current_pcm_by_user:
            self.current_pcm_by_user[user_id] = bytearray()
            self.segment_started_at[user_id] = datetime.now(JST)
        
        self.current_pcm_by_user[user_id].extend(pcm)
        self.last_voice_at[user_id] = now

    def flush_user(self, user_id):
        with self.audio_lock:
            self._flush_user(user_id)

    def _flush_user(self, user_id):
        # 古い箱を辞書から取り出し、その箱ごと書き出し側に渡す
        completed_pcm = self.current_pcm_by_user.pop(user_id, None)
        if not completed_pcm:
            return

        index = self.segment_count.get(user_id, 0) + 1
        self.segment_count[user_id] = index
        path = os.path.join(self.output_dir, f"{user_id}_{index}.wav")

        # 発話の開始時刻もPCMと一緒に書き出し側へ渡す
        started_at = self.segment_started_at.pop(user_id)
        job = self.wav_executor.submit(
            write_test_wav,
            path,
            completed_pcm,
            started_at,
            user_id,
            self.names_by_user[user_id],
            self.stt_executor,
        )


        self.wav_jobs.append(job)
        self.received_bytes[user_id] = (
            self.received_bytes.get(user_id, 0) + len(completed_pcm)
        )

    def flush_idle(self):
        with self.audio_lock:
            now = time.monotonic()

            for user_id in list(self.current_pcm_by_user):
                last = self.last_voice_at.get(user_id)

                if last is not None and now - last >= 1.5:
                    self._flush_user(user_id)

    async def monitor_idle(self, finished):
        while not finished.is_set():
            await asyncio.sleep(0.25)

            if not finished.is_set():
                self.flush_idle()

#====================
# イベントハンドラ
#====================
# Bot起動時処理
@bot.event
async def on_ready():
    print(f"Bot started: {bot.user}")

    # 統合辞書に登録されていないサーバーの場合は辞書を初期化
    for guild in bot.guilds:
        preset_dict(guild.id)
    
    # 追加辞書の初期化
    initialize_new_dict()
    
    # リマインダーループの開始
    print(f"[start loop: {datetime.now(JST)}]")
    bot.loop.create_task(per_minute_loop())

# 新規サーバー導入時処理
@bot.event
async def on_guild_join():
    print("[start: on_guild_join]")
    # 統合辞書に登録されていないサーバーの場合は辞書を初期化
    for guild in bot.guilds:
        preset_dict(guild.id)

# メッセージ受信時処理
@bot.event
async def on_message(message): 
    print("[start: on_message]")
 
    # Botのメッセージは無視
    if message.author.bot:
        return
    if message.guild is None:
        print("message.guild is None")
        return
    make_list_channels = all_data[message.guild.id]["make_list_channels"]
    ai_chat_channels = all_data[message.guild.id]["ai_chat_channels"]

    # コマンドは実行して終了
    if message.content.startswith("!"):
        await bot.process_commands(message)
        return
    
    # 管理者秘密のメッセージ
    if message.author.id == 889734500274286663 and message.content[:1] == ".":
        await message.delete()
        return

    # 録音セッションが開いているとき、該当チャンネルへのメッセージはeventsに追加する
    text = message.content.strip()
    if (
        active_meeting_session is not None
        and message.guild.id == active_meeting_session["guild_id"]
        and message.channel.id in active_meeting_session["text_channel_ids"]
        and text
        and active_meeting_session["collecting"] == True
    ):
        active_meeting_session["events"].append({
            "time": message.created_at,
            "name": message.author.nick or message.author.display_name or message.author.name,
            "text": text
        })
    
    # メッセージがリスト化対象チャンネルに投稿された場合、リスト化処理を行う
    if message.channel.id in make_list_channels:
        await handle_make_list(message)
 
    # AIチャットチャンネルへのメッセージで、Bot以外のメンションがない場合にのみAIチャット処理を行う
    has_other_mention = (
        any(user.id != bot.user.id for user in message.mentions)
        or bool(message.role_mentions)
        or message.mention_everyone
    )

    if message.channel.id in ai_chat_channels and not has_other_mention:
        await milkbot_talk(message)
    
    # その他のコマンドは実行
    await bot.process_commands(message)

# vc状況の変化を検知
@bot.event
async def on_voice_state_update(member, before, after):
    session = active_meeting_session

    if session is None or member.bot:
        return

    if member.guild.id != session["guild_id"]:
        return

    # ミュート・スピーカーミュートなどの変更は対象外
    if before.channel == after.channel:
        return

    voice_channel_id = session["voice_channel_id"]

    before_id = before.channel.id if before.channel else None
    after_id = after.channel.id if after.channel else None

    if voice_channel_id in (before_id, after_id):
        update_empty_voice_timer(session)

#===============
# コマンド定義
#===============
#---------------
# 管理関係
#---------------
#=====move_dict コマンド=====
@bot.command()
async def move_dict(ctx):
    guild_id = ctx.guild.id
    all_data[ctx.guild.id] = {}
    if reminders:
        all_data[guild_id]["reminders"] = reminders
    else:
        all_data[guild_id]["reminders"] = {}
    print(f'reminders: {reminders}')
    print(f'all_data[guild_id]["reminders"]: {all_data[guild_id]["reminders"]}')
    
    if votes:
        all_data[guild_id]["votes"] = votes
    else:
        all_data[guild_id]["votes"] = {}
    print(f'votes: {votes}')
    print(f'all_data[guild_id]["votes"]: {all_data[guild_id]["votes"]}')

    if proxy_votes:
        all_data[guild_id]["proxy_votes"] = proxy_votes
    else:
        all_data[guild_id]["proxy_votes"] = {}
    print(f'proxy_votes: {proxy_votes}')
    print(f'all_data[guild_id]["proxy_votes"]: {all_data[guild_id]["proxy_votes"]}')

    if make_list_channels:
        all_data[guild_id]["make_list_channels"] = make_list_channels["channels"] or []
    else:
        all_data[guild_id]["make_list_channels"] = []
    print(f'make_list_channels: {make_list_channels}')
    print(f'all_data[guild_id]["make_list_channels"]: {all_data[guild_id]["make_list_channels"]}')

    if log_texts:
        all_data[guild_id]["log_texts"] = log_texts
    else:
        all_data[guild_id]["log_texts"] = {}
    
    print(f"all_data: {all_data}")
    save_all_data()

    await ctx.message.delete()
    await ctx.send(f"統合辞書への移行が完了したよ🫡")

#=====dict_export コマンド=====
@bot.command()
async def dict_export(ctx):
    filename = "./data/all_data.json"
    await ctx.message.delete()
    await ctx.send("統合辞書のjsonファイルだよ🫡", file=discord.File(filename))

#---------------
# リマインダー関係
#---------------
#=====/remind コマンド=====
@bot.slash_command(name="remind", description="リマインダーをセットするよ")
@clean_slash_options
async def remind(
    ctx: discord.ApplicationContext,
    date: discord.Option(str, description="日付(yyyy/mm/dd)"),
    time: discord.Option(str, description="時刻(hh:mm)"),
    msg: discord.Option(str, description="内容"),
    channel: discord.Option(discord.TextChannel, description="通知するチャンネル", required=False),
    repeat: discord.Option(str, description="繰り返し単位", 
        choices=[
            discord.OptionChoice(name="日", value="day"),
            discord.OptionChoice(name="時間", value="hour"),
            discord.OptionChoice(name="分", value="minute")
        ],
        required=False
    ),
    interval: discord.Option(int, description="繰り返し間隔", default=0)
):
    reminders = all_data[ctx.guild.id]["reminders"]
    print(f"channel: {channel}")
    # 文字列引数からdatatime型に変換
    dt = datetime.strptime(f"{date} {time}", "%Y/%m/%d %H:%M").replace(tzinfo=JST)

    # チャンネルIDの取得
    if channel:
        channel_id = channel.id
    else:
        channel_id = ctx.channel.id
    
    # 過去時刻チェック
    if dt < datetime.now(JST):
        await ctx.interaction.response.send_message("️⚠️設定時刻が過去の日時だよ", ephemeral=True)
        return
    
    # add_reminder関数に渡す
    add_reminder(ctx.guild.id, dt, repeat, interval, channel_id, msg)

    await ctx.interaction.response.send_message(
        content=f"**{dt.strftime('%Y/%m/%d %H:%M')}** にリマインダーをセットしたよ🫡",
        ephemeral=True)
    print(f"予定を追加: {reminders[dt]}")

#=====/reminder_list コマンド=====
@bot.slash_command(name="reminder_list", description="リマインダーの一覧を表示するよ")
async def reminder_list(ctx: discord.ApplicationContext):
    reminders = all_data[ctx.guild.id]["reminders"]
    # 空のリストを作成
    items = []

    # remindersの中身を取り出してリストに格納
    for dt, value in reminders.items():
        dt_str = dt.strftime("%Y/%m/%d %H:%M")
        # 同一日時の予定をrmd_dtに分解
        for rmd_dt in value:
            channel = bot.get_channel(rmd_dt["channel_id"])
            if channel:
                mention = channel.mention
            else:
                mention = f"ID: {rmd_dt['channel_id']}"
            items.append((dt_str, mention, rmd_dt["msg"]))

    # リマインダー一覧をEmbedで表示        
    if items:
        embed = discord.Embed(title="リマインダー一覧", color=discord.Color.blue())
        for dt_txt, mention, msg in items:
            embed.add_field(name=dt_txt, value=f"{mention} - {msg}", inline=False)
        await ctx.interaction.response.send_message(embed=embed)
    # リマインダーが設定されていない場合のメッセージ
    else:
        await ctx.interaction.response.send_message("⚠️設定されているリマインダーがないよ", ephemeral=True)

#=====/reminder_delete コマンド=====
@bot.slash_command(name="reminder_delete", description="リマインダーを削除するよ")
async def reminder_delete(ctx: discord.ApplicationContext):
    reminders = all_data[ctx.guild.id]["reminders"]
    # リマインダーが設定されている場合、選択メニューを表示
    if reminders:
        view = ReminderSelect(ctx.guild.id, reminders)
        await ctx.interaction.response.send_message("削除するリマインダーを選んでね", ephemeral=True, view=view)
    # リマインダーが設定されていない場合のメッセージ
    else:
        await ctx.interaction.response.send_message("⚠️設定されているリマインダーがないよ", ephemeral=True)

#---------------
# 投票関係
#---------------
#=====/vote コマンド=====
@bot.slash_command(name="vote", description="投票を作成するよ")
@clean_slash_options
async def vote(ctx: discord.ApplicationContext,
    question: discord.Option(description="質問を書いてね"),
    opt_1: discord.Option(str,description="1番目の選択肢を書いてね"),
    opt_2: discord.Option(str,description="2番目の選択肢を書いてね", required=False),
    opt_3: discord.Option(str,description="3番目の選択肢を書いてね", required=False),
    opt_4: discord.Option(str,description="4番目の選択肢を書いてね", required=False),
    opt_5: discord.Option(str,description="5番目の選択肢を書いてね", required=False),
    opt_6: discord.Option(str,description="6番目の選択肢を書いてね", required=False),
    opt_7: discord.Option(str,description="7番目の選択肢を書いてね", required=False),
    opt_8: discord.Option(str,description="8番目の選択肢を書いてね", required=False),
    opt_9: discord.Option(str,description="9番目の選択肢を書いてね", required=False),
    opt_10: discord.Option(str,description="10番目の選択肢を書いてね", required=False)
): 
    # 選択肢をリストに格納
    raw_opts = [opt_1, opt_2, opt_3, opt_4, opt_5, opt_6, opt_7, opt_8, opt_9, opt_10]
    opts = [opt for opt in raw_opts if not isinstance(opt, discord.Option)]
    options = [opt for opt in opts if opt and opt.strip()]
    # リアクションリスト
    reacts = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
    reactions = reacts[:len(options)]
    # 選択肢の1文字目が絵文字ならリアクションリストを置き換え
    options, reactions = reaction_replace(options, reactions)
    # 選択肢表示を初期化
    description = ""

    # Embedで出力
    embed = make_poll_embed(options, reactions, question, description)
    await ctx.interaction.response.send_message(embed=embed)
    
    # リアクションを追加
    message = await ctx.interaction.original_response()
    for i in range(len(options)):
        await message.add_reaction(reactions[i])
    
    # 辞書に保存
    add_vote(ctx.guild.id, message.id, question, reactions, options, message.channel.id)

#=====/vote_add_option コマンド=====
@bot.slash_command(name="vote_add_option", description="投票に選択肢を追加するよ")
async def vote_add_option(ctx: discord.ApplicationContext):
    votes = all_data[ctx.guild.id]["votes"]
    if votes:
        view = VoteSelect(guild_id=ctx.guild.id, mode=VoteSelectMode.ADD_OPTION, voter=None, agent_id=None)
        await ctx.interaction.response.send_message("選択肢を追加する投票を選んでね", ephemeral=True, view=view)
    # 投票がない場合のメッセージ
    else:
        await ctx.interaction.response.send_message("⚠️実施中の投票がないよ", ephemeral=True)

#=====/vote_result コマンド=====
@bot.slash_command(name="vote_result", description="投票結果を表示するよ")
async def vote_result(
    ctx: discord.ApplicationContext,
    mode: str = discord.Option(description="集計モード",
        choices = [
            discord.OptionChoice(name="中間集計", value="mid"),
            discord.OptionChoice(name="最終結果", value="final")
        ]
    )
):
    votes = all_data[ctx.guild.id]["votes"]
    if votes:
        if mode == "mid":
            view = VoteSelect(guild_id=ctx.guild.id, mode=VoteSelectMode.MID_RESULT, voter=None, agent_id=None)
            await ctx.interaction.response.send_message("どの投票結果を表示するか選んでね", ephemeral=True, view=view)
        elif mode == "final":
            view = VoteSelect(guild_id=ctx.guild.id, mode=VoteSelectMode.FINAL_RESULT, voter=None, agent_id=None)
            await ctx.interaction.response.send_message("どの投票結果を表示するか選んでね", ephemeral=True, view=view)
        else:
            await ctx.interaction.response.send_message("⚠️選択モードの指定がまちがってるよ", ephemeral=True)

    # 投票がない場合のメッセージ
    else:
        await ctx.interaction.response.send_message("⚠️集計できる投票がないよ", ephemeral=True)

#=====/proxy_vote コマンド=====
@bot.slash_command(name="proxy_vote", description="本人の代わりに代理投票するよ")
async def proxy_vote(ctx: discord.ApplicationContext, voter: str = discord.Option(description="投票する本人の名前を書いてね")):
    votes = all_data[ctx.guild.id]["votes"]
    if votes:
        agent_id = ctx.interaction.user.id
        view = VoteSelect(guild_id=ctx.guild.id, mode=VoteSelectMode.PROXY_VOTE, voter=voter, agent_id=agent_id)
        await ctx.interaction.response.send_message("どの投票に代理投票するか選んでね", ephemeral=True, view=view)
    else:
        await ctx.interaction.response.send_message("⚠️代理投票できる投票がないよ", ephemeral=True)

#=====/cancel_proxy コマンド=====
@bot.slash_command(name="cancel_proxy", description="投票済みの代理投票を取り消すよ")
async def cancel_proxy(ctx: discord.ApplicationContext, voter: str = discord.Option(description="投票者名")):
    votes = all_data[ctx.guild.id]["votes"]
    if votes:
        agent_id = ctx.interaction.user.id
        view = VoteSelect(guild_id=ctx.guild.id, mode=VoteSelectMode.CANCEL_PROXY_VOTE, voter=voter, agent_id=agent_id)
        await ctx.interaction.response.send_message("代理投票を取り消しする投票を選んでね", ephemeral=True, view=view)
    else:
        await ctx.interaction.response.send_message("⚠️取り消しできる投票がないよ", ephemeral=True)

#=====!delete_vote コマンド====
@bot.command()
async def delete_vote(ctx):
    votes = all_data[ctx.guild.id]["votes"]
    if votes:
        view = VoteSelect(guild_id=ctx.guild.id, mode=VoteSelectMode.DELETE_VOTE, voter=None, agent_id=None)
        await ctx.message.delete()
        await ctx.send("どの投票を削除するか選んでね", view=view)
    else:
        await ctx.send("⚠️取り消しできる投票がないよ")

#=====context_reaction_count コマンド=====
@bot.message_command(name="context_reaction_count")
async def context_reaction_count(ctx: discord.ApplicationContext, message: discord.Message):
    if not message.reactions:
        await ctx.interaction.response.send_message(content="️⚠️リアクションがついてないよ", ephemeral=True)
        return

    await ctx.interaction.response.defer()
    print(message)
    msg_id = message.id
    
    dt, result = await make_vote_result(ctx, msg_id)
    # 結果表示処理
    await show_vote_result(ctx, dt, result, msg_id, "mid")
    # CSV作成処理
    await export_vote_csv(ctx, result, msg_id, dt, "mid")

#---------------
# メンバーリスト関係
#---------------
#=====/export_members コマンド=====
@bot.slash_command(name="export_members", description="サーバーのメンバーリストを出力するよ")
async def export_members(ctx: discord.ApplicationContext):
    await ctx.interaction.response.defer()
    guild = ctx.interaction.guild
    
    filename = f"./tmp/members_list_{datetime.now(JST).strftime('%Y%m%d_%H%M')}.csv"
    meta = {
        "# members_at": guild.name,
        "# collected_at": datetime.now(JST).strftime("%Y/%m/%d %H:%M")
    }
    header = ["user_id", "user_name", "display_name", "is_bot"]
    rows = [[member.id, member.name, member.nick or member.display_name or member.name, member.bot] async for member in guild.fetch_members(limit=None)]
    
    make_csv(filename, rows, meta, header)
    
    # discordに送信
    await ctx.interaction.followup.send(
        content="メンバー一覧のCSVだよ🫡",
        file=discord.File(filename)
    )

    # 一時ファイルの削除
    remove_tmp_file(filename)

#---------------
# OCR関係
#---------------
#=====/table_ocr コマンド=====
@bot.slash_command(name="table_ocr", description="表の画像からCSVを作成するよ")
@clean_slash_options
async def table_ocr(
    ctx: discord.ApplicationContext,
    counts: discord.Option(str, description="指定件数(件)", required=False),
    minutes: discord.Option(str, description="指定時間(分)", required=False)
):
    status_message = await ctx.respond(content=f"{bot.user.display_name}が考え中…🤔")

    # 指定した範囲のメッセージを取得
    messages = await collect_message(ctx.interaction.channel, counts, minutes)

    # メッセージから画像データを取得してリストに格納
    all_contents = []
    for message in messages:
        contents = await get_image(ctx.interaction.channel, message)
        if contents:
            all_contents.extend(contents)

    # visionからテキストを受け取ってCSV用に整形
    temp_rows = []
    for content in all_contents:
        rows = await extract_table_from_image(content)
        temp_rows.extend(rows)

    # 重複行を削除
    rows = remove_duplicate_rows(temp_rows)
    
    # csv作成処理
    filename = f"./tmp/ocr_{datetime.now(JST).strftime('%Y%m%d_%H%M')}.csv"
    make_csv(filename, rows)
    
    # CSVを出力
    await status_message.edit(
        content="OCR結果のCSVだよ🫡",
        file=discord.File(filename)
    )

    # 一時ファイルの削除
    remove_tmp_file(filename)

#=====context_ocr コマンド=====
@bot.message_command(name="context_ocr")
async def context_ocr(ctx: discord.ApplicationContext, message: discord.Message):

    if not message.attachments:
        await ctx.interaction.response.send_message(content="⚠️画像が添付されてないよ", ephemeral=True)
        return

    status_message = await ctx.respond(content=f"{bot.user.display_name}が考え中…🤔")

    # 画像ごとにOCR処理を実行してtemp_rowsに格納
    temp_rows = []
    for attachment in message.attachments:
        async with aiohttp.ClientSession() as session:
            async with session.get(attachment.url) as resp:
                content = await resp.read()
    
        # visionからテキストを受け取ってCSV用に整形
        temp_rows.extend(await extract_table_from_image(content))
    print(f"temp_rows:{temp_rows}")
    # 重複行を削除
    rows = remove_duplicate_rows(temp_rows)
    print(f"rows:{rows}")
    
    # csv作成処理
    filename = f"./tmp/ocr_{datetime.now(JST).strftime('%Y%m%d_%H%M')}.csv"
    make_csv(filename, rows)
    
    # CSVを出力
    await status_message.edit(
        content="OCR結果のCSVだよ🫡",
        file=discord.File(filename)
    )

    # 一時ファイルの削除
    remove_tmp_file(filename)

#---------------
# リスト化関係
#---------------
#=====add_listed_ch コマンド=====
@bot.command()
async def add_listed_ch(ctx):
    # コマンド実行チャンネルを取得
    channel_id = ctx.channel.id
    channel_name = ctx.channel.name

    # リスト化対象チャンネル辞書に登録
    add_make_list_channel(ctx.guild.id, channel_id)
    
    await ctx.message.delete()
    await ctx.send(f"{channel_name}をリスト化対象にしたよ🫡\n今後は改行ごとに別の項目としてリスト化されるよ\nリストから削除する場合は、ロングタップ(PCの場合は右クリック)して、アプリ→**remove_from_list**で削除できるよ\n---")

#=====remove_listed_ch コマンド=====
@bot.command()
async def remove_listed_ch(ctx):
    # コマンド実行チャンネルを取得
    channel_id = ctx.channel.id
    channel_name = ctx.channel.name

    # リスト化対象チャンネル辞書から削除
    remove_ch = remove_make_list_channel(ctx.guild.id, channel_id, channel_name)
    
    if remove_ch:
        await ctx.message.delete()
        await ctx.send(f"{channel_name}をリスト化対象から削除したよ🫡")
    else:
        await ctx.message.delete()
        await ctx.send(content=f"⚠️{channel_name}はリスト化対象ではないよ")

#=====remove_from_list コマンド=====
@bot.message_command(name="remove_from_list")
async def remove_from_list(ctx: discord.ApplicationContext, message: discord.Message):
    make_list_channels = all_data[ctx.guild.id]["make_list_channels"]
    # リスト化対象チャンネル内なら項目を削除
    if message.channel.id in make_list_channels:
        await message.delete()
        await ctx.interaction.response.send_message(content=f"{message.content}を削除したよ🫡", ephemeral=True)
    # リスト化対象チャンネル以外ならエラーを返す
    else:
        await ctx.interaction.response.send_message(content=f"️⚠️リストの項目以外は削除できないよ", ephemeral=True)

#---------------
# 会議ログ作成関係
#---------------
#=====/make_log コマンド=====
@bot.slash_command(name="make_log", description="指定時間前から現在までのメッセージのログと要約を作成するよ")
@clean_slash_options
async def make_log(
    ctx: discord.ApplicationContext,
    minutes: discord.Option(str, description="指定時間(分)", default=None)
):
    status_message = await ctx.respond(content=f"{bot.user.display_name}が考え中…🤔")

    # minutesの指定がなければ30分に設定
    if minutes is None:
        minutes = 30
    
    # 指定範囲内のメッセージidを取得
    channel = ctx.channel
    messages = await collect_message(channel=channel, minutes=minutes, counts=None)

    sorted_events = messages_to_events(messages)

    # メッセージがない場合はエラーを返す
    if sorted_events is None or len(sorted_events) == 0:
        return await status_message.edit(content="⚠️議事録作成するメッセージがないよ")

    await make_meeting_log(sorted_events, channel, status_message)

#---------------
# AIチャット関係
#---------------
#=====add_aichat_ch コマンド=====
@bot.command()
async def add_aichat_ch(ctx):
    # コマンド実行チャンネルを取得
    channel_id = ctx.channel.id
    channel_name = ctx.channel.name

    # リスト化対象チャンネル辞書に登録
    add_ai_channel(ctx.guild.id, channel_id)
    
    await ctx.message.delete()
    await ctx.send(f"{channel_name}でみるぼとお話しよう🐱")

#=====remove_aichat_ch コマンド=====
@bot.command()
async def remove_aichat_ch(ctx):
    # コマンド実行チャンネルを取得
    channel_id = ctx.channel.id
    channel_name = ctx.channel.name

    # リスト化対象チャンネル辞書から削除
    remove_ch = remove_ai_channel(ctx.guild.id, channel_id, channel_name)
    
    if remove_ch:
        await ctx.message.delete()
        await ctx.send(f"{channel_name}でのお話を終了したよ🐱")
    else:
        await ctx.message.delete()
        await ctx.send(content=f"⚠️{channel_name}はみるぼとお話してないよ")

#---------------
# メール文面作成関係
#---------------
#=====/npc_attack_mail コマンド=====
@bot.slash_command(name="npc_attack_mail", description="攻城予定メールの文面を作成するよ")
@clean_slash_options
async def npc_attack_mail(
    ctx: discord.ApplicationContext,
    date: discord.Option(str, description="日付"),
    time: discord.Option(str, description="時間"),
    target: discord.Option(str, description="攻城先"),
    main_force: discord.Option(str, description="殲滅"),
    tank_unit: discord.Option(str, description="兵器"),
    comment: discord.Option(str, description="備考", default=None)
):
    guild_id = ctx.guild.id
    npc_attack_plans = all_data[guild_id]["npc_attack_plans"]
    status_message = await ctx.respond(content=f"{bot.user.display_name}が考え中…🤔", ephemeral=True)

    dt = datetime.strptime(f"{date} {time}", "%Y/%m/%d %H:%M").replace(tzinfo=JST)
    add_npc_attack_plan(guild_id, dt, target, main_force, tank_unit, comment)
    message = make_attack_npc_mail(guild_id)

    await ctx.interaction.delete_original_response()
    await ctx.interaction.channel.send(content=message)

#=====/npc_attack_delete コマンド=====
@bot.slash_command(name="npc_attack_delete", description="攻城予定を削除するよ")
async def npc_attack_delete(ctx: discord.ApplicationContext):
    npc_attack_plans = all_data[ctx.guild.id]["npc_attack_plans"]
    # 攻城予定が設定されている場合、選択メニューを表示
    if npc_attack_plans:
        view = NpcAttackPlanSelect(ctx.guild.id, npc_attack_plans)
        await ctx.interaction.response.send_message("削除する攻城予定を選んでね", ephemeral=True, view=view)
    # 攻城予定が設定されていない場合のメッセージ
    else:
        await ctx.interaction.response.send_message("⚠️設定されている攻城予定がないよ", ephemeral=True)

#---------------
# 録音関係
#---------------
#=====/recording_start コマンド=====
@bot.slash_command(name="recording_start", description="録音を開始するよ")
async def recording_start(ctx: discord.ApplicationContext):
    global active_meeting_session

    # すでに録音セッションが存在している場合はエラーを返す
    if active_meeting_session is not None:
        await ctx.interaction.response.send_message("⚠️別の録音が実行中だよ", ephemeral=True)
        return

    # コマンド実行者がVCに参加していない場合はエラーを返す
    if ctx.author.voice is None:
        await ctx.interaction.response.send_message("⚠️先にVCに参加してね", ephemeral=True)
        return
    
    # コマンド実行チャンネルと、ボイスチャットチャンネルを取得
    command_channel = ctx.channel
    voice_channel = ctx.author.voice.channel

    if ctx.guild.voice_client is not None:
        await ctx.respond("⚠️すでにVCに接続しているよ", ephemeral=True)
        return

    # 録音セッションに記録を行う
    active_meeting_session = {
        "guild_id": ctx.guild.id,
        "voice_channel_id": voice_channel.id,
        "output_channel_id": command_channel.id,
        "text_channel_ids": {
            command_channel.id,
            voice_channel.id
        },
        "started_at": datetime.now(JST),
        "collecting": True,
        "publishing": False,
        "events": [],
    }

    session = active_meeting_session
    session["ready"] = False
    session["voice_client"] = None
    session["finished"] = asyncio.Event()
    session["audio_processed"] = False
    session["audio_errors"] = []
    session["processed_jobs"] = set()
    session["empty_voice_task"] = None

    await ctx.respond(f"{bot.user.display_name}が考え中…🤔")

    async def on_recording_finished(_sink):
        session["finished"].set()

    try:
        session["output_dir"] = tempfile.mkdtemp(prefix="meeting-voice-")
        session["wav_executor"] = ThreadPoolExecutor(max_workers=1)
        session["stt_executor"] = ThreadPoolExecutor(max_workers=1)

        session["sink"] = SpeechTestSink(
            session["output_dir"],
            session["wav_executor"],
            session["stt_executor"],
        )

        vc = await voice_channel.connect(timeout=10.0, reconnect=False)
        session["voice_client"] = vc
        vc.start_recording(session["sink"], on_recording_finished)

        session["idle_task"] = asyncio.create_task(
            session["sink"].monitor_idle(session["finished"])
        )

        session["ready"] = True
        update_empty_voice_timer(session)

    except Exception as e:
        session["collecting"] = False

        vc = session["voice_client"]
        if vc is not None:
            await vc.disconnect(force=True)

        executor = session.get("wav_executor")
        # 保存担当を先に終了し、STTへの追加依頼がなくなってから
        # STT担当を終了する
        for key in ("wav_executor", "stt_executor"):
            executor = session.get(key)
            if executor is not None:
                await asyncio.to_thread(executor.shutdown, wait=True)

        active_meeting_session = None
        print(f"[recording_start] {type(e).__name__}: {e}", flush=True)
        await ctx.interaction.edit_original_response(
            content="⚠️録音の開始に失敗したよ"
        )
        return

    await ctx.interaction.edit_original_response(
        content="⏺️ボイスチャットの録音を開始したよ🫡"
    )

#=====/recording_stop コマンド=====
@bot.slash_command(name="recording_stop", description="録音を停止するよ")
async def recording_stop(ctx: discord.ApplicationContext):
    global active_meeting_session

    session = active_meeting_session

    # 録音セッションを開始していない場合はエラーを返す
    if session is None:
        await ctx.interaction.response.send_message("⚠️今は録音してないよ", ephemeral=True)
        return
    
    # /recording_startと同じチャンネルでなければエラーを返す
    output_channel_id = session["output_channel_id"]
    if ctx.channel.id != output_channel_id:
        await ctx.interaction.response.send_message(f"⚠️録音を開始したチャンネル(<#{output_channel_id}>)で実行してね", ephemeral=True)
        return

    # eventsへの書き込みを停止
    if not session.get("ready", False):
        await ctx.respond("⚠️今は録音の準備中だよ", ephemeral=True)
        return

    if session["publishing"]:
        await ctx.respond("⚠️今は議事録作成処理中だよ", ephemeral=True)
        return

    await ctx.respond("⏹️録音を停止して、議事録を作っているよ…🤔")
    status_message = await ctx.interaction.original_response()

    await finish_recording(
        session,
        ctx.channel,
        status_message,
    )

"""
#=====/voice_receive_test コマンド=====
@bot.slash_command(name="voice_receive_test", description="VCの音声受信をテストするよ")
async def voice_receive_test(ctx: discord.ApplicationContext):
    voice = ctx.author.voice if isinstance(ctx.author, discord.Member) else None
    
    # コマンド実行者がVCに参加していない場合はエラーを返す
    if voice is None or voice.channel is None:
        await ctx.respond("⚠️先にVCに参加してね", ephemeral=True)
        return

    # すでに録音を開始している場合はエラーを返す
    if ctx.guild.voice_client is not None:
        await ctx.respond("⚠️すでに録音が開始されているよ", ephemeral=True)
        return

    # すでにセッションが開始されている場合はエラーを返す
    if active_meeting_session is not None:
        await ctx.respond("⚠️すでにセッションが開始されているよ", ephemeral=True)
        return

    await ctx.respond("🔊音声受信テストを準備中。BotがVCに入ったら話してね")

    # 変数の準備
    vc = None
    finished = asyncio.Event()
    test_events = []

    async def on_recording_finished(_sink):
        # 録音の終了を待ってから、残った発話を取り出す
        finished.set()

    try:
        vc = await voice.channel.connect(timeout=10.0, reconnect=False)

        output_dir = tempfile.mkdtemp(prefix="voice-test-")
        # WAVは1本ずつ書き出す
        with (
            ThreadPoolExecutor(max_workers=1) as stt_executor,
            ThreadPoolExecutor(max_workers=1) as wav_executor,
        ):
            sink = SpeechTestSink(
                output_dir,
                wav_executor,
                stt_executor,
            )
            vc.start_recording(sink, on_recording_finished)
            await asyncio.sleep(10)
            vc.stop_recording()
            await asyncio.wait_for(finished.wait(), timeout=10)

            # 次の発話が来ないまま終了した区間も書き出す
            for user_id in list(sink.current_pcm_by_user):
                sink.flush_user(user_id)

            # 保存・文字起こしが完了した結果を、
            # Discordのイベントループ側でeventsへ追加する
            pending = [
                wait_audio_job(job)
                for job in sink.wav_jobs
            ]
            errors = []

            for completed in asyncio.as_completed(pending):
                try:
                    event = await completed
                except Exception as e:
                    errors.append(e)
                    print(
                        f"[voice_receive_test] STT error: "
                        f"{type(e).__name__}: {e}",
                        flush=True,
                    )
                    continue

                if event is not None:
                    path = os.path.join(
                        output_dir,
                        event.pop("_wav_filename"),
                    )
                    test_events.append(event)

                    try:
                        await asyncio.to_thread(os.remove, path)
                        print(
                            f"[voice_receive_test] deleted: {path}",
                            flush=True,
                        )
                    except OSError as e:
                        errors.append(e)
                        print(
                            f"[voice_receive_test] WAV削除失敗: "
                            f"{path}: {e}",
                            flush=True,
                        )

            test_events.sort(key=lambda item: item["time"])

            print(
                f"[voice_receive_test] events={test_events}",
                flush=True,
            )

            if errors:
                raise RuntimeError(
                    f"{len(errors)}件の保存・文字起こしに失敗しました"
                ) from errors[0]

            if test_events:
                status_message = await ctx.channel.send(
                    f"{bot.user.display_name}が考え中…🤔"
                )
                await make_meeting_log(
                    test_events,
                    ctx.channel,
                    status_message,
                )

        print(f"[voice_receive_test] bytes_by_user={sink.received_bytes}", flush=True)
        result = f"⏹️テスト終了。音声を受信したユーザーは {len(sink.received_bytes)} 人だよ"
    except Exception as e:
        print(f"[voice_receive_test] {type(e).__name__}: {e}", flush=True)
        result = "⚠️音声受信テストに失敗したよ。VPSのログを確認してね"
    finally:
        if vc is not None:
            await vc.disconnect(force=True)

    await ctx.interaction.edit_original_response(content=result)
"""

# Botを起動
bot.run(os.getenv("DISCORD_TOKEN"))