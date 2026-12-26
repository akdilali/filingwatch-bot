#!/bin/bash

# Go to the project folder (make sure this path is correct)
cd "$(dirname "$0")"

# Write the date to the log file
echo "Starting bot run at $(date)" >> bot_scheduler.log

# Activate the virtual environment
if [ -d "venv" ]; then
    source venv/bin/activate
elif [ -d ".venv" ]; then
    source .venv/bin/activate
else
    # If there is no venv, try the global python or fail
    echo "Virtual environment not found!" >> bot_scheduler.log
fi

# Run the bot (in tweeting mode)
# If you only want a preview, use 'preview' instead of 'run'
python3 -u main_v2.py run | tee -a bot_scheduler.log

echo "Bot run finished at $(date)" >> bot_scheduler.log
echo "----------------------------------------" >> bot_scheduler.log
