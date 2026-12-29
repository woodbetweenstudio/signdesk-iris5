CONTEXTS = {
    "clinic": {
        "name": "Clinic",
        "hint": "A conversation at a medical clinic front desk, including check-in, appointments, and interpreters.",
        "samples": [
            {"id": "checkin", "label": "Check in for an appointment", "text": "Hello, I have an appointment this morning. I'm here to check in, and I communicate in ASL."},
            {"id": "interpreter", "label": "Ask for an interpreter", "text": "I need an ASL interpreter for my appointment. Has one been requested?"},
            {"id": "directions", "label": "Ask where to wait", "text": "Where should I wait, and how will you let me know when the doctor is ready?"},
        ],
        "replies": [
            "Welcome. Please take a seat. I will come and get you when we are ready.",
            "I will request an ASL interpreter for you.",
            "Please show me your appointment confirmation. You can hand it to me directly.",
            "I understand. Would you like me to repeat that or write it down?",
        ],
    },
    "school": {
        "name": "School office",
        "hint": "A conversation in a school office with a Deaf parent or visitor about students, meetings, and pickup.",
        "samples": [
            {"id": "checkin", "label": "Pick up a student", "text": "Hello, I'm here to pick up my child early today."},
            {"id": "interpreter", "label": "Request an interpreter", "text": "I would like an ASL interpreter at my child's parent-teacher meeting."},
            {"id": "directions", "label": "Ask about a meeting", "text": "I'm here for a meeting with the principal. Where should I go?"},
        ],
        "replies": [
            "Welcome to the school office. How can I help you today?",
            "I will call the classroom and let them know you are here.",
            "I will arrange an ASL interpreter for the meeting.",
            "Please wait here. I will come get you when they are ready.",
        ],
    },
    "desk": {
        "name": "Front desk",
        "hint": "A conversation between a Deaf visitor and staff at a public front desk.",
        "samples": [
            {"id": "checkin", "label": "Check in as a visitor", "text": "Hello, I'm here for a meeting. Where do I sign in?"},
            {"id": "interpreter", "label": "Request an interpreter", "text": "I communicate in American Sign Language. Can you get an interpreter?"},
            {"id": "directions", "label": "Ask for directions", "text": "Could you tell me where the accessible entrance and the elevator are?"},
        ],
        "replies": [
            "Welcome. Please use the visitor sign-in form here.",
            "I will let the person you are visiting know that you have arrived.",
            "The elevator is down the hall on your right. I can show you the way.",
            "Please wait a moment. I will come back with more information.",
        ],
    },
}

URGENT = {
    "help": {"role": "visitor", "label": "I need help now", "text": "I need help right now. I am Deaf and communicate in ASL."},
    "emergency": {"role": "visitor", "label": "Call emergency services", "text": "This is an emergency. Please call 911 now."},
    "interpreter": {"role": "visitor", "label": "I need an interpreter", "text": "I need a human ASL interpreter. Please arrange one."},
    "repeat": {"role": "visitor", "label": "I don't understand", "text": "I don't understand. Please repeat that more simply."},
    "staff_help": {"role": "staff", "label": "Help is coming", "text": "I understand you need help. I am getting assistance now."},
    "staff_evacuate": {"role": "staff", "label": "Please leave the building", "text": "This is an emergency. Please follow me and leave the building now."},
}
