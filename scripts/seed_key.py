import sys
import secrets
from database import SessionLocal
from models import APIKey
from app.security.auth import _hash

def main():
    owner_id = sys.argv[1] if len(sys.argv) > 1 else "demo_user"
    raw_key = f"sk_live_{secrets.token_hex(16)}"
    
    db = SessionLocal()
    try:
        db.add(APIKey(key_hash=_hash(raw_key), owner_id=owner_id))
        db.commit()
        print("\n" + "="*50)
        print(f"✅ API Key created for owner: {owner_id}")
        print(f"🔑 Key: {raw_key}")
        print("⚠️  SAVE THIS KEY. It will not be shown again.")
        print("="*50 + "\n")
    finally:
        db.close()

if __name__ == "__main__":
    main()