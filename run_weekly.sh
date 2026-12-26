#!/bin/bash

# Go to the project directory (critical for cron)
cd "$(dirname "$0")"

# Log file
LOG_FILE="bot_scheduler.log"

echo "==========================================" >> $LOG_FILE
echo "📅 WEEKLY RUN STARTED: $(date)" >> $LOG_FILE

# Load the .env file safely (avoids export errors)
if [ -f .env ]; then
    set -a
    source .env
    set +a
fi

# Activate the virtual environment
source .venv/bin/activate

# Run the bot in 'stats-weekly' mode - append the output to the log
python main_v2.py stats-weekly >> $LOG_FILE 2>&1

echo "🏁 WEEKLY RUN FINISHED: $(date)" >> $LOG_FILE
echo "==========================================" >> $LOG_FILE
