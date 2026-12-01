"""Klien minimal untuk Groq Chat Completions."""

import requests

from config import GROQ_API_KEY, GROQ_MODEL

GROQ_CHAT_COMPLETIONS_URL = "https://api.groq.com/openai/v1/chat/completions"


class GroqServiceError(RuntimeError):
    """Kesalahan aman dari integrasi Groq."""


class GroqNotConfiguredError(GroqServiceError):
    """API key Groq belum tersedia."""


def ask_groq(prompt: str) -> str:
    """Kirim prompt eksplisit pengguna ke Groq dan kembalikan jawabannya."""
    if not GROQ_API_KEY:
        raise GroqNotConfiguredError("GROQ_API_KEY belum dikonfigurasi")

    try:
        response = requests.post(
            GROQ_CHAT_COMPLETIONS_URL,
            headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
            json={
                "model": GROQ_MODEL,
                "messages": [
                    {
                        "role": "system",
                        "content": "Jawab dalam bahasa Indonesia dengan jelas dan ringkas.",
                    },
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.4,
                "max_tokens": 700,
            },
            timeout=(5, 20),
        )
        response.raise_for_status()
        answer = response.json()["choices"][0]["message"]["content"]
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
        raise GroqServiceError("Permintaan Groq gagal") from exc

    if not isinstance(answer, str) or not answer.strip():
        raise GroqServiceError("Groq mengembalikan jawaban kosong")
    return answer.strip()
