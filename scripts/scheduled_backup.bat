@echo off
cd /d "C:\Users\sereg\OneDrive\Desktop\Kursach\tul_analyzer"
"C:\Users\sereg\OneDrive\Desktop\Kursach\tul_analyzer\.venv\Scripts\python.exe" scripts\backup.py >> data\backup_log.txt 2>&1
