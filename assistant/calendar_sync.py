import logging
logger = logging.getLogger(__name__)

import datetime
try:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    GOOGLE_CALENDAR_AVAILABLE = True
except ImportError:
    GOOGLE_CALENDAR_AVAILABLE = False
    Request = None
    Credentials = None
    InstalledAppFlow = None
    build = None
    HttpError = Exception
from assistant.speech import speak

# Compatibility constant; consent is owned by workspace.auth.
SCOPES = ["https://www.googleapis.com/auth/calendar"]

def get_calendar_service():
    """Use the shared, noninteractive Workspace credential source."""
    try:
        from assistant.workspace import auth as workspace_auth
        creds = workspace_auth.load_saved_credentials()
        if creds is None or not build:
            return None
        return build("calendar", "v3", credentials=creds)
    except Exception as error:
        logger.warning("Google Calendar unavailable (%s)", type(error).__name__)
        return None

def get_upcoming_events(max_results=5):
    """Retrieves upcoming events from the user's primary calendar."""
    service = get_calendar_service()
    if not service:
        return "Could not connect to Google Calendar."
        
    try:
        # Aware UTC: naive utcnow() is deprecated and the manual "Z" suffix
        # existed only to patch what utcnow() could not say.
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        speak("Checking your schedule.")
        
        events_result = (
            service.events()
            .list(
                calendarId="primary",
                timeMin=now,
                maxResults=max_results,
                singleEvents=True,
                orderBy="startTime",
            )
            .execute()
        )
        events = events_result.get("items", [])

        if not events:
            speak("You have no upcoming events.")
            return "No upcoming events found."

        result_str = "Here is your schedule:\\n"
        for event in events:
            start = event["start"].get("dateTime", event["start"].get("date"))
            # Format time slightly for TTS reading if possible, or just return it to LLM
            result_str += f"- {event['summary']} at {start}\\n"
            
        speak(f"You have {len(events)} upcoming events.")
        return result_str
        
    except HttpError as error:
        return f"An error occurred accessing Calendar: {error}"

def schedule_event(summary, start_time_str, duration_minutes=60):
    """
    Schedules an event on the user's primary calendar.
    start_time_str should be parsable by LLM (e.g. ISO 8601 or similar context).
    For simplicity, if it fails to parse perfectly, we use a basic parse or let the LLM pass ISO.
    """
    service = get_calendar_service()
    if not service:
        return "Could not connect to Google Calendar."
        
    try:
        # We expect the LLM to provide ISO format or something clean, e.g. "2024-05-15T10:00:00-07:00"
        # If the LLM passes a loose string, we might need dateparser. 
        # But for now we trust the LLM JSON schema instructions to pass strict ISO format.
        
        # Simple validation
        from dateutil import parser
        try:
            start_time = parser.parse(start_time_str)
        except (ValueError, OverflowError, TypeError):
            return f"Failed to parse time string: {start_time_str}. Please use ISO format like YYYY-MM-DDTHH:MM:SS"
            
        end_time = start_time + datetime.timedelta(minutes=int(duration_minutes))
        
        event = {
            'summary': summary,
            'start': {
                'dateTime': start_time.isoformat(),
                'timeZone': 'UTC',
            },
            'end': {
                'dateTime': end_time.isoformat(),
                'timeZone': 'UTC',
            },
        }

        event = service.events().insert(calendarId='primary', body=event).execute()
        speak(f"Event {summary} scheduled successfully.")
        return f"Event created: {event.get('htmlLink')}"
        
    except Exception as e:
        speak("I ran into an error scheduling the event.")
        return f"Error scheduling event: {e}"
