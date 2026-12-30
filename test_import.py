"""Test script to verify all modules can be imported correctly."""
import sys
import os

# Add the project root to the path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def test_imports():
    """Test that all modules can be imported."""
    try:
        print("Testing module imports...")

        from modules.config import Settings
        print("[OK] Settings imported")

        from modules.config import paths, preferences
        print("[OK] Config modules imported")

        from modules.dualsense import DualSense, adaptive_trigger
        print("[OK] DualSense modules imported")

        from modules.forzamotorsport import UDPListener, parse_sled_packet, parse_dash_packet
        print("[OK] Forza Motorsport modules imported")

        from modules.forzamotorsport import Controller, TriggerAnimations
        print("[OK] Effects modules imported")

        from modules import loop
        print("[OK] Loop module imported")

        # Test Settings creation
        s = Settings()
        print(f"[OK] Settings created: udp_port={s.udp_port}, packet_format={s.packet_format}")

        # Test packet parsing functions exist
        assert callable(parse_sled_packet), "parse_sled_packet should be callable"
        assert callable(parse_dash_packet), "parse_dash_packet should be callable"
        print("[OK] Packet parsing functions are callable")

        print("\n[SUCCESS] All imports successful!")
        return True

    except ImportError as e:
        print(f"\n[ERROR] Import error: {e}")
        return False
    except Exception as e:
        print(f"\n[ERROR] Unexpected error: {e}")
        return False

if __name__ == "__main__":
    success = test_imports()
    sys.exit(0 if success else 1)
