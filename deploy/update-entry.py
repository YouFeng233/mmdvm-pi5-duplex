"""Trusted maintenance entry point, installed outside the application tree."""
import sys
sys.path.insert(0, '/usr/lib/dmr-updater')
from dmr_dashboard.update_worker import main
main()
