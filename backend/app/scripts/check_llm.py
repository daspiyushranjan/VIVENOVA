import sys
import re
from pathlib import Path
from google import genai
from app.config import settings

def main():
    api_key = settings.GEMINI_API_KEY
    if not api_key:
        print("ERROR: GEMINI_API_KEY is missing from environment/config.")
        sys.exit(1)

    try:
        client = genai.Client(api_key=api_key)
        
        # Test candidate models in order: fast lite models first
        candidates = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash-lite"]
        working_model = None
        working_output = None

        for cand in candidates:
            try:
                response = client.models.generate_content(
                    model=cand,
                    contents="Say 'DeskPilot Online' in two words."
                )
                if response and response.text:
                    working_model = cand
                    working_output = response.text.strip()
                    break
            except Exception:
                continue

        if not working_model:
            print("ERROR: Could not verify any candidate Gemini model.")
            sys.exit(1)

        print(f"SUCCESS: Working model: {working_model} (Response: '{working_output}')")

        # Update GEMINI_MODEL in backend/.env without altering other lines
        env_path = Path(__file__).resolve().parent.parent.parent / ".env"
        if env_path.exists():
            content = env_path.read_text(encoding="utf-8")
            if "GEMINI_MODEL=" in content:
                content = re.sub(r"GEMINI_MODEL=[^\r\n]+", f"GEMINI_MODEL={working_model}", content)
            else:
                content += f"\nGEMINI_MODEL={working_model}\n"
            env_path.write_text(content, encoding="utf-8")
            print(f"Updated backend/.env with GEMINI_MODEL={working_model}")

        return working_model

    except Exception as e:
        error_msg = str(e)
        if api_key in error_msg:
            error_msg = error_msg.replace(api_key, "[REDACTED_API_KEY]")
        print(f"ERROR: Gemini verification failed: {error_msg}")
        sys.exit(1)

if __name__ == "__main__":
    main()
