from flask import Flask, request, jsonify
import requests

app = Flask(__name__)

OLLAMA_URL = "http://localhost:11434/api/generate"

@app.route("/fix", methods=["POST"])
def fix_code():
    code = request.json["code"]

    prompt = f"""
Bạn là senior software engineer.

Phân tích lỗi và sửa đoạn code sau.
Chỉ trả về code đã sửa.

{code}
"""

    response = requests.post(
        OLLAMA_URL,
        json={
            "model": "qwen3:8b",
            "prompt": prompt,
            "stream": False
        }
    )

    result = response.json()
    return jsonify({
        "fixed_code": result["response"]
    })

if __name__ == "__main__":
    app.run(port=5000)