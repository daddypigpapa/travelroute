@echo off
rem Daily (Task Scheduler): resume Opinet gas station collection up to the daily quota,
rem then rewrite app\static\stations.json. Log: data\opinet\daily.log. See docs\data-collection-plan.md 2-1.
cd /d "%~dp0.."
set PYTHONIOENCODING=utf-8
echo ==== %date% %time% >> "data\opinet\daily.log"
".venv\Scripts\python.exe" "scripts\build_stations.py" >> "data\opinet\daily.log" 2>&1
