"""The fixed sentences of a report in Hindi. As kannada.py; wording.py finds them.

WRITTEN BY A MACHINE AND NOT YET CHECKED BY A PERSON WHO SPEAKS HINDI.
"""
# Why a severity was given (detection.rule and detection.assess)
REASONS = {
    "Someone may be in danger now": "हो सकता है कि कोई अभी खतरे में हो",
    "A possible request for care always reaches a person quickly":
        "मदद का संभावित अनुरोध हमेशा जल्दी किसी अधिकारी तक पहुँचता है",
    "Said in plain words and expected within a day":
        "सीधे शब्दों में कहा गया है और एक दिन के भीतर होने की आशंका है",
    "Expected within a day, but only implied":
        "एक दिन के भीतर होने की आशंका है, पर सीधे नहीं कहा गया, केवल इशारा है",
    "Names who, where, when or how": "बताया गया है कि कौन, कहाँ, कब या कैसे",
    "Some detail, or a time is given": "कुछ विवरण या समय बताया गया है",
    "Said in plain words, without detail or a time":
        "सीधे शब्दों में कहा गया है, पर न विवरण है, न समय",
    "Vague: no detail and no time": "अस्पष्ट है: न विवरण है, न समय",
    "Set when the passage was first read. It is never lowered automatically":
        "यह स्तर इस हिस्से की पहली जाँच में तय हुआ था। यह अपने आप कभी कम नहीं किया जाता",
    "A weapon is turned on a person":
        "किसी व्यक्ति के खिलाफ हथियार की बात कही गई है",
    "A weapon is turned on a person, and it is expected within a day":
        "किसी व्यक्ति के खिलाफ हथियार की बात कही गई है और एक दिन के भीतर होने की आशंका है",
    "Harm to a person is stated with a time, a meeting, a condition or repetition":
        "किसी व्यक्ति को नुकसान पहुँचाने की बात समय, मुलाकात या शर्त के साथ कही गई है, या बार-बार कही गई है",
    "Vague, and the reading is uncertain":
        "अस्पष्ट है, और यह अर्थ निश्चित नहीं है",
    "Set by the officer who listed these words":
        "यह स्तर उस अधिकारी ने तय किया है जिसने ये शब्द सूची में जोड़े",
}
DOUBTS = {
    "words are missing beside it or the transcript is unfinished":
        "इसके आसपास शब्द छूटे हुए हैं या प्रतिलेख अधूरा है",
    "the reading is uncertain": "यह अर्थ निश्चित नहीं है",
    "the words could mean something else": "इन शब्दों का दूसरा अर्थ हो सकता है",
}

# Whole sentences (intelligence.py)
SENTENCES = {
    "The transcript itself supports no harmless reading.":
        "प्रतिलेख में किसी हानिरहित अर्थ का कोई आधार नहीं है।",
    "The words may have been meant in their usual sense.":
        "हो सकता है कि ये शब्द अपने सामान्य अर्थ में कहे गए हों।",
    "Word patterns found a weapon that the speaker says they will bring or use, close to words that intimidate or promise harm. The AI model did not report it. Read the lines and listen to the call to decide.":
        "बोलने वाले ने हथियार लाने या इस्तेमाल करने की बात कही है, और पास में डराने या नुकसान पहुँचाने वाले शब्द मिले हैं। AI मॉडल ने इसे नहीं बताया। फैसला करने के लिए पंक्तियाँ पढ़ें और कॉल सुनें।",
    # What is uncertain about a finding
    "The translation is uncertain. Rely on the original words.":
        "अनुवाद निश्चित नहीं है। मूल शब्दों पर ही भरोसा करें।",
    "Found by an earlier version of the analysis, which gave no translation.":
        "इसे विश्लेषण के पुराने संस्करण ने पहचाना था, जिसने अनुवाद नहीं दिया था।",
    "The AI was not sure of this reading.": "AI इस अर्थ के बारे में निश्चित नहीं था।",
    "Words are missing near this passage, or the transcript is unfinished.":
        "इस हिस्से के पास शब्द छूटे हुए हैं, या प्रतिलेख अधूरा है।",
    "The time is an estimate for the whole line, not for the quoted words.":
        "यह पूरी पंक्ति का अनुमानित समय है, उद्धृत शब्दों का नहीं।",
    "The time is that of the whole line: the words have no times of their own.":
        "यह पूरी पंक्ति का समय है: शब्दों का अपना अलग समय नहीं है।",
    "Who spoke was not identified.": "किसने कहा, इसकी पहचान नहीं हुई।",
    "The speaker label comes from the speech service and names no one.":
        "बोलने वाले का लेबल वाणी सेवा का दिया हुआ है और किसी व्यक्ति का नाम नहीं बताता।",
    "The newest analysis of the whole call did not find this again. It stays open until an officer "
    "decides.": "पूरी कॉल के नवीनतम विश्लेषण में यह दोबारा नहीं मिला। अधिकारी के निर्णय तक यह खुला रहेगा।",
    # What to check
    "Listen to the passage, with what comes before and after it.":
        "इस हिस्से को, इसके पहले और बाद की बातों के साथ सुनें।",
    "Check now that the person is safe and well.":
        "अभी जाँचें कि वह व्यक्ति सुरक्षित और ठीक है।",
    "Have someone who speaks the language confirm the translation.":
        "वह भाषा जानने वाले किसी व्यक्ति से अनुवाद की पुष्टि कराएँ।",
    # The overall risk
    "Officers called every finding a false alarm.":
        "अधिकारियों ने हर संकेत को झूठा अलर्ट बताया है।",
    "The analysis found no potential threat. It can miss things.":
        "विश्लेषण में कोई संभावित खतरा नहीं मिला। कुछ बातें इससे छूट सकती हैं।",
    "Not assessed.": "आकलन नहीं हुआ।",
    "The analysis is still running.": "विश्लेषण अभी चल रहा है।",
    "Part of the transcript could not be analysed, so this may be too low.":
        "प्रतिलेख के एक हिस्से का विश्लेषण नहीं हो सका, इसलिए यह स्तर वास्तविकता से कम हो सकता है।",
    "A private call is never analysed.": "निजी कॉल का विश्लेषण कभी नहीं किया जाता।",
    "There is no transcript to assess yet.": "आकलन के लिए अभी कोई प्रतिलेख नहीं है।",
    # Limits of the transcript and the analysis
    "Part of this call was not transcribed.": "इस कॉल के एक हिस्से का प्रतिलेख नहीं बना।",
    "This recording does not show which voice is the prisoner's. Speaker numbers are the speech "
    "service's guess. Where the AI's text says who spoke, listen before relying on it.":
        "इस रिकॉर्डिंग से पता नहीं चलता कि कैदी की आवाज़ कौन सी है। बोलने वालों की संख्याएँ वाणी सेवा का अनुमान हैं। "
        "जहाँ AI ने लिखा है कि किसने कहा, वहाँ भरोसा करने से पहले सुनें।",
    "The times of the lines are estimates: the speech service gave none.":
        "पंक्तियों के समय अनुमानित हैं: वाणी सेवा ने समय नहीं दिया।",
    "Part of the transcript could not be analysed. Ask for it again.":
        "प्रतिलेख के एक हिस्से का विश्लेषण नहीं हो सका। फिर से विश्लेषण कराएँ।",
    "An earlier transcript of this call was analysed too. Its alerts are in the alert list and not in "
    "this report.": "इस कॉल के पुराने प्रतिलेख का भी विश्लेषण हुआ था। उसके अलर्ट, अलर्ट की सूची में हैं, इस रिपोर्ट में नहीं।",
}

# Sentences with a number or another sentence in them (wording.py)
SHAPES = {
    "stop": "।",
    "held": "{reason}। मध्यम स्तर पर ही रखा गया है, क्योंकि {doubt}",
    "held_high": "{reason}। उच्च स्तर पर ही रखा गया है, क्योंकि {doubt}",
    "only": "मौजूद 1 संकेत का स्तर: {reason}।",
    "highest": "{n} संकेतों में सबसे ऊँचा स्तर: {reason}।",
    "aside": "अधिकारी द्वारा झूठे अलर्ट बताए गए {n} संकेत गिने नहीं गए हैं।",
    "missing": "{n} जगह शब्द छूटे हुए हैं।",
    "dropped": "उद्धृत शब्द प्रतिलेख में न होने के कारण {n} और संकेत छोड़ दिए गए।",
    "part": "भाग {i} / {n}: ",
}
