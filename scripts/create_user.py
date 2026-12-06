"""Admin creates an employee login:  python scripts/create_user.py <login_id> [--admin]"""
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio import db  # noqa: E402

if len(sys.argv) < 2:
    sys.exit(__doc__)
pw = getpass.getpass("Password: ")
if len(pw) < 8 or pw != getpass.getpass("Again: "):
    sys.exit("Password must be 8+ characters and match.")
db.create_user(sys.argv[1], pw, "admin" if "--admin" in sys.argv else "employee")
print("Saved login", sys.argv[1].lower())
