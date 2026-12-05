@echo off
rem Builds dist\StorageScout.exe (one file, no Python needed) and dist\StorageScout.zip for sharing.
rem Needs: python -m pip install pyinstaller pillow
cd /d "%~dp0.."
python tools\make_icon.py || exit /b 1
python -m PyInstaller --onefile --windowed --noconfirm --clean --name StorageScout ^
  --icon "%cd%\scout\assets\icon.ico" ^
  --add-data "%cd%\scout\assets;scout\assets" ^
  --version-file "%cd%\tools\version_info.txt" ^
  --workpath "%TEMP%\storagescout-build" --specpath "%TEMP%\storagescout-build" --distpath dist ^
  run.py || exit /b 1
powershell -NoProfile -Command "Compress-Archive -Force -Path dist\StorageScout.exe, 'dist\How to run.txt' -DestinationPath dist\StorageScout.zip"
echo Done: dist\StorageScout.exe and dist\StorageScout.zip
