@echo off
setlocal
cd /d "%~dp0"

set "PYTHON=.venv\Scripts\python.exe"
set "MISSING="

if not exist "%PYTHON%" (
    echo ERROR: The project virtual environment was not found.
    echo From this folder, run:
    echo   py -3.12 -m venv .venv
    echo   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    echo Then prepare data and model artifacts using the commands in README.md.
    pause
    exit /b 1
)

if not exist "data\processed\retail_sales_daily.csv" set "MISSING=%MISSING% daily-data"
if not exist "models\retail_rf_pipeline.joblib" set "MISSING=%MISSING% trained-model"
if not exist "reports\model_metrics.json" set "MISSING=%MISSING% evaluation-metrics"

if not "%MISSING%"=="" (
    echo ERROR: Required generated artifacts are missing:%MISSING%
    echo Reproduce the synthetic data, features, model, and metrics with:
    echo   .\.venv\Scripts\python.exe -m src.data_pipeline
    echo   .\.venv\Scripts\python.exe -m src.features
    echo   .\.venv\Scripts\python.exe -m src.train_pipeline
    pause
    exit /b 1
)

if not exist "database\retailiq.sqlite3" (
    echo ERROR: The local SQLite database has not been initialized.
    echo Run this once, then start the application again:
    echo   .\.venv\Scripts\python.exe -m src.database
    pause
    exit /b 1
)

echo Starting RetailIQ at http://127.0.0.1:5000/
echo Press Ctrl+C to stop the local server.
"%PYTHON%" app.py %*
if errorlevel 1 (
    echo.
    echo RetailIQ exited with an error. Review the messages above and README.md.
    pause
    exit /b 1
)

endlocal
