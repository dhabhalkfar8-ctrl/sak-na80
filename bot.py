import asyncio
import hashlib
import html
import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from groq import AsyncGroq
from telegram import Bot

# =========================
# إعدادات ريحانة
# =========================
CHANNEL_ID = "@Athar_Dz_Islamicc"
TIMEZONE = ZoneInfo("Asia/Riyadh")  # توقيت مكة المكرمة
GROQ_MODEL = "openai/gpt-oss-120b"

# الختم الثابت أسفل كل منشور
FOOTER_TEXT = "ܟ•ܝܝܝـ݊ܭܙ̤ߺܢ̇ߺܘ݉ וࡅٜߺܢ̇ߺܘ̈ ועܢ̇ߺבlߺɹɹɹߺܙ̤ߺܘ̈•ܟ"
FOOTER_URL = "https://t.me/huru_3nvr"

# تُحفظ السجلات على Volume /data في Railway إن كان متاحاً.
DATA_DIR = Path("/data") if Path("/data").is_dir() else Path(".")
HISTORY_FILE = DATA_DIR / "rayhana_history.json"
MAX_HISTORY = 100

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger("rayhana")
# مكتبة httpx تسجل رابط كل طلب إلى تيليجرام، والرابط يحتوي توكن البوت.
logging.getLogger("httpx").setLevel(logging.WARNING)

POSTS = [
    {
        "id": "morning",
        "hour": 7,
        "kind": "short",
        "theme": "سكينة إيمانية وطمأنينة القلب بذكر الله والتوكل عليه",
        "instruction": (
            "اكتب خاطرة إيمانية قصيرة جداً، عميقة وهادئة، من 20 إلى 45 كلمة. "
            "اجعلها عن السكينة والأنس بالله والرضا والتوكل. "
            "يمكن أن تكون حكمة أصلية، ولا تنسبها إلى عالم أو إلى النبي ﷺ."
        ),
    },
    {
        "id": "noon",
        "hour": 12,
        "kind": "short",
        "theme": "خواطر وجدانية وفضفضة هادئة",
        "instruction": (
            "اكتب خاطرة وجدانية إيمانية قصيرة من 20 إلى 45 كلمة، "
            "بلغة شاعرية رقيقة فيها صدق الشعور والهدوء والرجاء، "
            "من دون مبالغة أو تكلف أو نسبة الكلام إلى أحد."
        ),
    },
    {
        "id": "evening",
        "hour": 17,
        "kind": "short",
        "theme": "كلمات أهل العلم ومعاني تزكية النفس",
        "instruction": (
            "اكتب تذكرة إيمانية قصيرة من 20 إلى 45 كلمة عن تزكية النفس "
            "والقرب من الله. يجوز أن تستلهم المعاني العامة لكلام أهل العلم، "
            "لكن لا تضع اقتباساً بين علامتي تنصيص ولا تنسب عبارة حرفية إلى عالم "
            "إلا إذا كنت متيقناً من لفظها ومصدرها. الأفضل صياغة معنى أصيل بلا نسبة."
        ),
    },
    {
        "id": "couples",
        "hour": 21,
        "kind": "long",
        "theme": "المودة والرحمة والسكينة بين الزوجين",
        "instruction": (
            "اكتب منشوراً للزوجين في نحو 180 كلمة (بين 165 و195 كلمة)، "
            "يشرح معنى واحداً متكاملاً في الحياة الزوجية: الرفق أو حسن العشرة "
            "أو الاحتواء أو التغافل أو الوفاء أو الرحمة أو إصلاح الخلاف. "
            "اجعل النبرة هادئة وشاعرية ودافئة، وعلى هدي الأخلاق النبوية. "
            "لا تخترع حديثاً ولا تنسب للنبي ﷺ قولاً غير موثق، ولا تجعل النص وعظاً قاسياً."
        ),
    },
]

SYSTEM_PROMPT = """
أنتِ ريحانة، محررة عربية تكتب لقناة إيمانية هادئة.
اكتبي بالعربية الفصحى السهلة، بنبرة أنثوية رقيقة ووجدانية، شاعرية بلا مبالغة،
تحمل السكينة والطمأنينة والصدق، وتلامس القلب بكلمات قليلة ومعانٍ عميقة.
ابتعدي عن اللهجة العامية، الحشو، الافتتاحيات مثل (إليك المنشور)، الهاشتاغات،
الإيموجي الزائد، التكرار، والتكلف.
كل منشور يجب أن يبدأ في السطر الأول بعنوان قصير محصور حرفياً بين • و •،
مثل: •حين يطمئن القلب•.
بعد العنوان ابدئي النص مباشرة.
لا تضعي توقيعاً أو رابطاً أو تذييلاً؛ سيضاف التذييل آلياً.
لا تختلقي آيات أو أحاديث أو أقوالاً منسوبة للعلماء، ولا تقدمي الخاطرة الأصلية
على أنها نص مأثور. عند ذكر معنى شرعي، اجعليه صحيحاً عاماً ومحترماً.
أخرجي نص المنشور فقط، دون شرح لطريقة كتابته.
""".strip()


def load_history():
    try:
        if HISTORY_FILE.exists():
            data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
    except Exception:
        logger.exception("تعذر قراءة سجل المنشورات")
    return []


def save_history(history):
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        temp_file = HISTORY_FILE.with_suffix(".tmp")
        temp_file.write_text(
            json.dumps(history[-MAX_HISTORY:], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temp_file.replace(HISTORY_FILE)
    except Exception:
        logger.exception("تعذر حفظ سجل المنشورات")


def word_count(text):
    return len(re.findall(r"\S+", text))


def normalize_post(text):
    text = (text or "").replace("**", "").strip()
    text = re.sub(r"^\s*```(?:text|markdown)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```\s*$", "", text)
    text = text.strip().strip('"“”')
    # ضمان وجود عنوان بالصيغة المطلوبة في أول سطر
    first_line = text.splitlines()[0].strip() if text else ""
    if not (first_line.startswith("•") and first_line.endswith("•")):
        text = "•وقفة تلامس القلب•\n\n" + text
    return text


async def generate_post(client, post_type, history):
    recent = history[-18:]
    previous_titles = [item.get("title", "") for item in recent if item.get("title")]
    previous_texts = [item.get("text", "")[:100] for item in recent[-8:]]

    prompt = f"""
نوع المنشور: {post_type['theme']}
المطلوب: {post_type['instruction']}

عناوين نُشرت مؤخراً، تجنبي تكرارها أو إعادة معناها:
{json.dumps(previous_titles, ensure_ascii=False)}

مقتطفات من منشورات سابقة لتجنب التشابه:
{json.dumps(previous_texts, ensure_ascii=False)}

اكتبي فكرة جديدة ومختلفة، مع الالتزام التام بالتعليمات.
"""
    fallback = None
    for attempt in range(3):
        response = await client.chat.completions.create(
            model=GROQ_MODEL,
            temperature=0.82,
            # النموذج يفكر قبل الكتابة، والتفكير يُحسب من نفس الحد.
            max_completion_tokens=4000 if post_type["kind"] == "long" else 2000,
            reasoning_effort="low",
            include_reasoning=False,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
        )
        choice = response.choices[0]
        text = normalize_post(choice.message.content or "")
        body = "\n".join(text.splitlines()[1:]).strip()
        count = word_count(body)

        # لا نقبل رداً فارغاً أو مقطوعاً في منتصفه
        if count and choice.finish_reason != "length":
            if post_type["kind"] == "short" and 15 <= count <= 55:
                return text
            if post_type["kind"] == "long" and 155 <= count <= 205:
                return text
            fallback = text

        prompt += (
            "\nتنبيه مهم: أعد كتابة المنشور مع ضبط طوله بدقة. "
            + ("اجعله بين 20 و45 كلمة." if post_type["kind"] == "short"
               else "اجعله بين 165 و195 كلمة تقريباً.")
        )

    if fallback:
        logger.warning(
            "تعذر ضبط طول المنشور تماماً بعد المحاولات؛ سيتم استخدام آخر صياغة. النوع: %s",
            post_type["id"],
        )
    return fallback


async def publish_post(bot, client, post_type, history):
    try:
        text = await generate_post(client, post_type, history)
        if not text:
            logger.error("لم يُنتج النموذج نصاً كاملاً؛ لم يُنشر شيء. النوع: %s", post_type["id"])
            return
        title = text.splitlines()[0].strip()

        # منع إعادة نشر النص نفسه حرفياً
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if any(item.get("hash") == digest for item in history):
            logger.warning("تم تخطي منشور مكرر: %s", title)
            return

        safe_text = html.escape(text)
        safe_footer = html.escape(FOOTER_TEXT)
        message = (
            f"{safe_text}\n\n"
            f'<a href="{FOOTER_URL}">{safe_footer}</a>'
        )

        await bot.send_message(
            chat_id=CHANNEL_ID,
            text=message,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )

        history.append({
            "hash": digest,
            "title": title,
            "text": text,
            "type": post_type["id"],
            "published_at": datetime.now(TIMEZONE).isoformat(),
        })
        save_history(history)
        logger.info("نُشر بنجاح: %s", title)

    except Exception:
        logger.exception("فشل نشر النوع %s", post_type["id"])


async def check_channel_access(bot):
    try:
        member = await bot.get_chat_member(CHANNEL_ID, bot.id)
        if member.status == "administrator" and member.can_post_messages:
            logger.info("البوت مشرف في %s ويستطيع النشر.", CHANNEL_ID)
        else:
            logger.error("البوت لا يملك صلاحية النشر في %s.", CHANNEL_ID)
    except Exception:
        logger.exception("تعذر التحقق من صلاحية البوت في %s", CHANNEL_ID)


async def main():
    token = os.getenv("TELEGRAM_TOKEN", "").strip()
    groq_key = os.getenv("GROQ_API_KEY", "").strip()

    if not token or not groq_key:
        raise RuntimeError(
            "يرجى إضافة TELEGRAM_TOKEN و GROQ_API_KEY في متغيرات Railway."
        )

    bot = Bot(token=token)
    client = AsyncGroq(api_key=groq_key)
    history = load_history()

    await bot.initialize()
    await check_channel_access(bot)
    scheduler = AsyncIOScheduler(timezone=TIMEZONE)

    for post_type in POSTS:
        scheduler.add_job(
            publish_post,
            trigger=CronTrigger(
                hour=post_type["hour"],
                minute=0,
                timezone=TIMEZONE,
            ),
            args=[bot, client, post_type, history],
            id=f"rayhana_{post_type['id']}",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=900,
        )

    scheduler.start()
    logger.info("ريحانة تعمل الآن بتوقيت مكة المكرمة.")
    logger.info("مواعيد النشر: 07:00، 12:00، 17:00، 21:00.")
    logger.info("عدد المنشورات المحفوظة في السجل: %s", len(history))

    try:
        # نشر فوري للتجربة: PUBLISH_NOW = morning أو noon أو evening أو couples
        now_id = os.getenv("PUBLISH_NOW", "").strip()
        if now_id:
            post_type = next((p for p in POSTS if p["id"] == now_id), None)
            if post_type:
                await publish_post(bot, client, post_type, history)
            else:
                logger.error("قيمة PUBLISH_NOW غير معروفة: %s", now_id)

        await asyncio.Event().wait()
    finally:
        scheduler.shutdown(wait=False)
        await client.close()
        await bot.shutdown()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("تم إيقاف ريحانة.")
