"""python -m pvpp_authority_ref keygen PATH : create an owner-only evaluation key file; prints the public key."""
import sys
from . import keygen, IssuerError

if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "keygen":
        sys.exit("usage: python -m pvpp_authority_ref keygen PATH")
    try:
        print(keygen(sys.argv[2]))
    except IssuerError as e:
        sys.exit(f"keygen refused: {e}")
