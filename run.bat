@echo off
rem Start the interactive CLI using the project virtual environment.
call .\venv\Scripts\activate
python -m eve_trade
call deactivate
