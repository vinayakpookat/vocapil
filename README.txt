VOCABPIL - free German vocabulary bot (Telegram + Gemini + GitHub Actions)
==========================================================================
STEP 1  Get 3 free things
  a) Telegram token  : Telegram -> @BotFather -> /newbot  (you already have this)
  b) Chat ID         : send /start to your bot, open
                       https://api.telegram.org/botYOUR_TOKEN/getUpdates
                       and copy the number after "chat":{"id":
  c) Gemini API key  : https://aistudio.google.com -> "Get API key" (free, no card)

STEP 2  Test on your PC (VS Code)
  1. Unzip, then File -> Open Folder -> the vocabpil folder
  2. Copy ".env.example", rename the copy to ".env", paste your 3 values
  3. Terminal:   pip install -r requirements.txt
  4. Terminal:   python vocabpil.py morning --force
     -> 3 NEW words arrive in Telegram.  Then try:
     python vocabpil.py afternoon --force
     python vocabpil.py night --force
     python vocabpil.py sunday_revision --force
     python vocabpil.py sunday_story --force

STEP 3  Make it automatic (GitHub, free)
  1. Create a free account at github.com -> New repository -> name: vocabpil -> Private
  2. Upload ALL files and folders of this project (drag and drop onto the repo page).
     Do NOT upload your .env file.
     If the ".github" folder is missing after upload: click Add file -> Create new file,
     type  .github/workflows/vocabpil.yml  as the name and paste the contents of that file.
  3. Repo -> Settings -> Secrets and variables -> Actions -> "New repository secret". Add 3:
        TELEGRAM_TOKEN   CHAT_ID   GEMINI_API_KEY
  4. Repo -> Settings -> Actions -> General -> Workflow permissions ->
     "Read and write permissions" -> Save
  5. Repo -> Actions tab -> Vocabpil -> Run workflow -> choose "morning" -> Run.
     A green tick and a Telegram message means it works. Done!

SCHEDULE (India time)
  Mon-Sat 08:00 (3 words), 14:00 (2 words), 20:00 (3 words) = 8 new words/day
  Sunday  09:00 revision of the week, 09:30 story + quiz
  GitHub can be 5-30 minutes late at busy times. That is normal.

CHANGE THINGS
  Level (A1, A2, B1...) : edit LEVEL in .env, or on GitHub add a Variable named LEVEL
  Words per slot        : edit SLOT_COUNTS near the top of vocabpil.py
  If Gemini says model not found: add a Variable GEMINI_MODEL with a current model
                                  name from aistudio.google.com

NOTE: new words are saved in data/words.json so they never repeat.
