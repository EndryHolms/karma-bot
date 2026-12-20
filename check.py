import os
from dotenv import load_dotenv
from google import genai

load_dotenv()

api_key = os.environ.get("GEMINI_API_KEY", "")
client = genai.Client(api_key=api_key)

print(f"🔑 Ключ: {api_key[:5]}... (Перевіряю доступні моделі)")
print("-" * 30)

try:
    for m in client.models.list():
        actions = getattr(m, "supported_actions", None) or []
        if "generateContent" in actions or not actions:
            print(f"✅ Доступна модель: {m.name}")
except Exception as e:
    print(f"❌ ПОМИЛКА: {e}")

print("-" * 30)
