import { useCallback } from "react";
import { useAccessibility, type UiLocale } from "../../context/AccessibilityContext";

const EXTRA_HOME_COPY = {
  en: {
    // Home & VoiceRecorder
    "extra.voiceControlLabel": "Voice input control",
    "extra.voiceCorrectionLabel": "Voice correction control",
    "extra.speakCorrection": "Speak a correction",
    "extra.listening": "Listening — speak clearly",
    "extra.micWaiting": "Waiting for microphone permission...",
    "extra.micUnsupportedBrowser": "Microphone recording unsupported in this browser",
    "extra.micRequiresHttps": "Microphone requires localhost or HTTPS",
    "extra.recordingHint":
      "Up to 60 seconds (10 MB). When you stop, AutoCore places the text in the box below for your review.",
    "extra.unsupportedBrowserHint":
      "Your browser does not support audio recording. You can type or dictate with Wispr Flow below.",
    "extra.insecureContextHint":
      "Open AutoCore on localhost or HTTPS to record audio. Typing and Wispr Flow dictation still work.",
    "extra.sttUnavailableHint":
      "Local speech recognition is not ready right now. Typing and Wispr Flow dictation work normally below.",
    "extra.micReadyHintPrefix": "Tap to record an instruction in English,",
    "extra.micReadyHintSuffix": "or Hinglish. Nothing runs until you review and approve.",
    "extra.micIssue": "Microphone issue",
    "extra.elapsedTime": "Elapsed time {seconds} seconds of {max}",
    "extra.recordingStoppedAnnounce": "Recording stopped. Transcribing your audio.",
    "extra.transcriptReviewAnnounce": "Transcription placed into the instruction box for your review.",
    "extra.transcriptChoiceAnnounce":
      "Transcription ready. Choose whether to append or replace your text.",
    "extra.noSpeechAnnounce": "No speech detected.",
    "extra.transcriptFallbackMsg":
      "Transcription unavailable. Typing and Wispr Flow still work.",
    "extra.transcriptErrorFallback":
      "Unable to transcribe audio right now. Your text is preserved.",
    "extra.exampleInsertedAnnounce": "Inserted example instruction: {example}",
    "extra.clearedAnnounce": "Instruction cleared.",
    "extra.replacedAnnounce": "Replaced instruction with transcript.",
    "extra.appendedAnnounce": "Appended transcript.",
    "extra.understandingAnnounce": "Understanding your instruction.",
    "extra.freshCommandAnnounce": "Started a fresh command.",
    "extra.supportsLanguagesLead": "Supports English,",
    "extra.supportsLanguagesTail":
      "(Hindi), and Hinglish. You can type directly or dictate into this box with Wispr Flow. Press Enter for a new line.",

    // CapabilityNotice
    "extra.systemDetails": "System details",
    "extra.technicalModelDetails": "Technical model details",
    "extra.speechSttLabel": "Speech (STT)",
    "extra.llmLabel": "Language model (LLM)",
    "extra.rulesLabel": "Built-in text rules",
    "extra.defaultTimezoneLabel": "Default timezone",
    "extra.refreshStatus": "Refresh status",
    "extra.available": "available",
    "extra.unavailable": "unavailable",

    // PlanStatusBanner & ActionPlan
    "extra.reviewYourPlan": "Review your plan",
    "extra.startNewCommand": "Start new command",
    "extra.startNewCommandQuestion": "Start a new command?",
    "extra.keepCurrentPlan": "Keep current plan",
    "extra.discardAndStartNew": "Discard and start new",
    "extra.discardConfirmBody":
      "You have unexecuted actions or unsaved text in your current plan. Starting a new command will clear this workspace.",
    "extra.actionPlanPreviewAria": "Action plan preview",
    "extra.commandOutcomeAria": "Command outcome",
    "extra.emptyPlanHint":
      "Submit an instruction above to build a reviewable plan. Nothing runs until you approve and run it.",
    "extra.planCancelledTitle": "Plan cancelled",
    "extra.workflowStagesAria": "Workflow stages",
    "extra.stage1": "1. Your instruction",
    "extra.stage2": "2. Review your plan",
    "extra.stage3": "3. Resolve questions",
    "extra.stage4": "4. Approve actions",
    "extra.stage5": "5. Run approved actions",
    "extra.stage6": "6. Review results",
    "extra.activeActionsMeta": "v{version} · {count} active action{plural} · {timezone} · {mode}",
    "extra.modeLlmShort": "Local AI",
    "extra.modeFallbackShort": "Built-in rules",
    "extra.readSummaryAloud": "Read summary aloud",
    "extra.stopReadingAloud": "Stop reading aloud",
    "extra.refreshPlan": "Refresh plan",
    "extra.planUpdatedTitle": "Plan updated — review required",
    "extra.connectionInterruptedTitle": "Connection interrupted during execution",
    "extra.checkLatestStatus": "Check latest plan status",
    "extra.couldNotComplete": "Could not complete request",
    "extra.plannedActionsAria": "Planned actions",
    "extra.removeDialogTitle": "Remove action from plan?",
    "extra.keepAction": "Keep action",
    "extra.removeActionBtn": "Remove action",
    "extra.couldNotRemoveAction": "Could not remove action",
    "extra.removeActionQuestion": "Remove {title} from this plan?",
    "extra.linkedActionsWarn":
      "Linked actions ({names}) may also be affected or require your approval again.",

    // PlanChangeSummary
    "extra.planDiffTitle": "Plan updated (version {from} → {to})",
    "extra.changesApplied": "Changes applied across linked actions:",
    "extra.addedToPlan": " — added to plan",
    "extra.removedFromPlan": " — removed from plan",
    "extra.approvalClearedBadge": "Approval cleared",
    "extra.reapprovalDiffNote":
      "Previously approved affected actions require your approval again before running.",

    // ClarificationPanel
    "extra.clarificationHeader": "Answer {count} question{plural} before approving",
    "extra.clarificationBlockedNote":
      "Approval and execution are blocked until these details are confirmed.",
    "extra.clarificationQuestionsAria": "Clarification questions",
    "extra.saveAnswer": "Save answer",
    "extra.typeToEnableSave": "Type an answer above to enable Save answer.",
    "extra.cancelActionHint": "Do not want this action? Cancel it from the plan.",
    "extra.cancelThisAction": "Cancel this action",
    "extra.hintContactLabel": "Enter phone number or email address",
    "extra.hintContactPlaceholder": "e.g. +919800000101 or name@example.com",
    "extra.hintOffsetLabel": "Or enter minutes before or a specific date and time",
    "extra.hintOffsetPlaceholder": "e.g. 20 or tomorrow 9 AM",
    "extra.hintStartLabel": "Or enter a clear date and time",
    "extra.hintStartPlaceholder": "e.g. tomorrow 11 AM or 2026-11-29 10:30 AM",
    "extra.hintDefaultLabel": "Or type your answer",
    "extra.hintDefaultPlaceholder": "Enter your answer...",

    // ActionCard & ActionEditDialog
    "extra.selectActionAria": "Select {title}",
    "extra.updatedPrefix": "Updated:",
    "extra.previousApprovalCleared": "Previous approval cleared — please review and approve again.",
    "extra.subjectLabel": "Subject",
    "extra.readFullMessage": "Read full message",
    "extra.linkedTo": "Linked to: {names}",
    "extra.approveBtn": "Approve",
    "extra.removeBtn": "Remove",
    "extra.pendingDatetimeToken": "[date & time — pending clarification]",
    "extra.pendingTimeToken": "[time — pending clarification]",
    "extra.fieldEvent": "Event",
    "extra.fieldWhen": "When",
    "extra.fieldDuration": "Duration",
    "extra.fieldLocation": "Location",
    "extra.fieldCalendarExport": "Calendar export",
    "extra.fieldTask": "Task",
    "extra.fieldDue": "Due",
    "extra.fieldTaskToComplete": "Task to complete",
    "extra.fieldTaskToUpdate": "Task to update",
    "extra.fieldNewTitle": "New title",
    "extra.fieldReminder": "Reminder",
    "extra.fieldRemindAt": "Remind at",
    "extra.fieldTiming": "Timing",
    "extra.fieldRecipient": "Recipient",
    "extra.minutesUnit": "{minutes} minutes",
    "extra.minutesBeforeUnit": "{minutes} minutes before",
    "extra.pendingTaskFallback": "Pending task",
    "extra.editDialogTitle": "Edit: {title}",
    "extra.editDialogWarning":
      "Saving edits updates the plan version and clears previous approval for this action (and any linked actions).",
    "extra.couldNotSaveChanges": "Could not save changes",
    "extra.eventTitleLabel": "Event title",
    "extra.startDateTimeLabel": "Start date & time ({timezone})",
    "extra.durationMinutesLabel": "Duration (minutes)",
    "extra.locationOptionalLabel": "Location (optional)",
    "extra.notesOptionalLabel": "Notes (optional)",
    "extra.calendarExportTitleLabel": "Calendar export title",
    "extra.taskTitleLabel": "Task title",
    "extra.dueDateTimeLabel": "Due date & time (optional, {timezone})",
    "extra.descriptionOptionalLabel": "Description (optional)",
    "extra.taskNameCompleteLabel": "Task name to complete",
    "extra.reminderTitleLabel": "Reminder title",
    "extra.minutesBeforeLinkedLabel": "Minutes before linked event (0–10080)",
    "extra.minutesBeforeHelp": "Leave set to keep this reminder linked to the appointment time.",
    "extra.reminderDateTimeLabel": "Reminder date & time ({timezone})",
    "extra.recipientNameLabel": "Recipient name",
    "extra.phoneNumberLabel": "Phone number",
    "extra.whatsappMessageLabel": "WhatsApp message",
    "extra.emailAddressLabel": "Email address",
    "extra.emailBodyLabel": "Email body",
    "extra.saveChangesBtn": "Save changes",
    "extra.valEventTitle": "Event title is required.",
    "extra.valDuration": "Duration must be between 5 and 1440 minutes.",
    "extra.valValidDateTime": "Enter a valid date and time.",
    "extra.valTaskTitle": "Task title is required.",
    "extra.valValidDueDate": "Enter a valid due date and time.",
    "extra.valTaskName": "Task name is required.",
    "extra.valReminderTitle": "Reminder title is required.",
    "extra.valOffsetEmpty": "Enter minutes before the linked event (0–10080).",
    "extra.valOffsetRange": "Reminder offset must be between 0 and 10080 minutes.",
    "extra.valChooseReminderTime": "Please choose a reminder date and time.",
    "extra.valValidReminderTime": "Enter a valid reminder date and time.",
    "extra.valWaEmpty": "WhatsApp message text cannot be empty.",
    "extra.valPhoneInvalid":
      "Enter a valid international number (e.g. +919800000101) or 10-digit Indian mobile.",
    "extra.valEmailSubject": "Email subject cannot be empty.",
    "extra.valEmailBody": "Email body cannot be empty.",
    "extra.valEmailAddress": "Enter a valid email address.",

    // ApprovalPanel & Voice Confirm
    "extra.approvalSectionTitle": "Approval & execution",
    "extra.approvalSummaryAria": "Plan approval status summary",
    "extra.waitingApprovalCount": "{count} waiting for approval",
    "extra.approvedReadyCount": "{count} approved & ready to run",
    "extra.questionsRemaining": "{count} question{plural} remaining",
    "extra.blockedCount": "{count} blocked",
    "extra.cancelledCount": "{count} cancelled",
    "extra.clarificationBlocksApproval":
      "Answer the open question(s) above first. Approval and execution stay disabled until every blocking question is resolved.",
    "extra.approvalNeverAutoRuns":
      "Approving confirms the plan details above. Approving never runs anything automatically.",
    "extra.approveAllPending": "Approve all pending ({count})",
    "extra.approveSelectedCount": "Approve selected ({count})",
    "extra.rejectSelectedCount": "Reject selected ({count})",
    "extra.rejectPlan": "Reject plan",
    "extra.readyToRunPrefix": "Ready to run:",
    "extra.readyToRunSummary": "Running will carry out {count} approved action{plural}:",
    "extra.runningApproved": "Carrying out your approved actions...",
    "extra.runSelectedApproved": "Run selected approved ({count})",
    "extra.runApprovedActions": "Run approved actions ({count})",
    "extra.cancelApprovedActions": "Cancel approved actions",
    "extra.rejectDialogTitle": "Reject pending actions in this plan?",
    "extra.keepPlan": "Keep plan",
    "extra.rejectPendingActions": "Reject pending actions",
    "extra.rejectDialogWarn":
      "This marks all unexecuted pending or approved actions in this plan as cancelled. Already completed actions will not be undone.",
    "extra.voiceConfirmBtn": "Voice Confirm",
    "extra.voiceConfirmTitle": "Voice-guided confirmation",
    "extra.voiceConfirmHelp":
      "Speak or dictate your confirmation for this plan (for example: “Yes, approve”, “Approve calendar only”, “Cancel plan”, or “Execute”). Approving never runs actions automatically.",
    "extra.voiceConfirmRecordBtn": "Speak confirmation",
    "extra.voiceConfirmTranscriptLabel": "Recognized confirmation transcript",
    "extra.voiceConfirmTranscriptPlaceholder":
      "Speak using the microphone above or dictate/type your confirmation...",
    "extra.voiceConfirmSubmitBtn": "Submit voice decision",
    "extra.voiceConfirmDisambiguate": "Select the specific action you meant:",

    // ExecutionResults
    "extra.resultsHeading": "Results",
    "extra.actionFailedTitle": "Action failed",
    "extra.actionFailedDefault": "This action did not succeed.",
    "extra.retryThisAction": "Retry this action",
    "extra.unknownOutcomeTitle": "Outcome uncertain — check before acting again",
    "extra.unknownOutcomeBody":
      "This action timed out or was interrupted. Check your local calendar, reminders, or drafts before retrying so nothing happens twice.",
    "extra.blockedByDepTitle": "Blocked by dependency",
    "extra.blockedByDepDefault": "An earlier step did not complete.",
    "extra.cancelledTruthNote": "Cancelled — no changes were made for this step.",
    "extra.calendarSavedLocal":
      "Saved in AutoCore's local calendar (not synced automatically to Google Calendar or an external clinic).",
    "extra.downloadingIcs": "Downloading .ics…",
    "extra.downloadIcsCalendar": "Download .ics calendar file",
    "extra.downloadIcsFile": "Download .ics file",
    "extra.couldNotDownloadIcs": "Could not download .ics file",
    "extra.icsDownloadFailedDefault": "Unable to download the .ics calendar file right now.",
    "extra.reminderSavedLocal":
      "Reminder saved locally. Reminders alert you while AutoCore is open; background OS notifications when closed are not guaranteed.",
    "extra.waPreparedPrefix": "Prepared only — AutoCore has",
    "extra.waPreparedNot": "not",
    "extra.waPreparedSuffix":
      "sent this WhatsApp message. Open WhatsApp and tap Send yourself.",
    "extra.openWhatsApp": "Open WhatsApp",
    "extra.copyUnavailableManual":
      "Copy unavailable — select the message text above manually.",
    "extra.emailSavedPrefix": "Saved locally as a draft — AutoCore has",
    "extra.emailSavedSuffixShort": "sent this email. Open your email app to review and send.",
    "extra.emailSavedSuffixLong":
      "sent this email. This draft is too long for a mailto link; copy the text below into your email app.",
    "extra.openEmailDraft": "Open email draft",
    "extra.copyEmailText": "Copy email text",
    "extra.revertedBadge": "Reverted",

    // Guided Mode (7 steps)
    "extra.guidedBannerTitle": "Guided mode active",
    "extra.guidedStepOf": "Step {step} of 7",
    "extra.guidedStep1": "1. Tell AutoCore",
    "extra.guidedStep2": "2. Review understood",
    "extra.guidedStep3": "3. Answer clarification",
    "extra.guidedStep4": "4. Review final actions",
    "extra.guidedStep5": "5. Approve/Reject",
    "extra.guidedStep6": "6. Execute",
    "extra.guidedStep7": "7. Result",
    "extra.guidedBack": "Back",
    "extra.guidedContinue": "Continue",
    "extra.guidedCancel": "Cancel",
    "extra.guidedRepeatSpeech": "Repeat spoken guidance",
    "extra.guidedPlainSummary": "Plain-language summary",
    "extra.guidedStep1Hint":
      "Tap the microphone button to speak, or write your request below. Nothing runs without your approval.",
    "extra.guidedStep2Hint":
      "Check if AutoCore understood your request correctly before moving forward.",
    "extra.guidedStep3Hint":
      "Please answer the question(s) below so AutoCore has the exact details.",
    "extra.guidedStep4Hint":
      "Review each proposed action. You can edit details or remove an action.",
    "extra.guidedStep5Hint":
      "Choose Approve to authorize these actions, or Reject to cancel. Approving never executes yet.",
    "extra.guidedStep6Hint":
      "Your actions are approved. Tap Run approved actions when you are ready.",
    "extra.guidedStep7Hint":
      "Review the results below. Eligible local actions can be undone safely.",

    // Briefing / Templates / Onboarding / Retrieval extras
    "extra.dailyBriefingBtn": "Daily Briefing",
    "extra.welcomeGuideBtn": "Welcome guide",
    "extra.briefingLoading": "Loading daily briefing...",
    "extra.openCalendar": "Open Calendar",
    "extra.openTasks": "Open Tasks",
    "extra.openReminders": "Open Reminders",
    "extra.openHistory": "Open History",
    "extra.templateIntervalUnit": "day(s) / week(s)",
    "extra.onboardingMicTitle": "Voice microphone vs Wispr Flow",
    "extra.onboardingMicDesc":
      "Tap Start speaking for built-in voice transcription, or dictate directly into the text box with Wispr Flow.",
    "extra.onboardingClarifyTitle": "Clarifications & corrections",
    "extra.onboardingClarifyDesc":
      "If a time or contact is unclear, AutoCore asks you first. You can also type corrections like “10 nahi, 11 baje” before approving.",
    "extra.onboardingApprovalTitle": "Separate approval & execution",
    "extra.onboardingApprovalDesc":
      "Approving confirms details only—nothing runs until you press Run approved actions. Fictional example: “Schedule a dental checkup Friday at 4 PM”.",
    "extra.onboardingDraftsTitle": "Local drafts & bounded undo",
    "extra.onboardingDraftsDesc":
      "WhatsApp, Email, and .ics files are prepared locally and never sent automatically. Local tasks, events, and reminders support Undo.",
    "extra.onboardingA11yTitle": "Language, Guided Mode & text size",
    "extra.onboardingA11yDesc":
      "Switch between English and हिंदी anytime, turn on Guided Mode for larger 44px+ buttons, or enable spoken summaries.",
  },
  hi: {
    // Home & VoiceRecorder
    "extra.voiceControlLabel": "आवाज़ इनपुट नियंत्रण",
    "extra.voiceCorrectionLabel": "आवाज़ सुधार नियंत्रण",
    "extra.speakCorrection": "सुधार बोलें",
    "extra.listening": "सुन रहे हैं — स्पष्ट बोलें",
    "extra.micWaiting": "माइक्रोफ़ोन अनुमति की प्रतीक्षा है...",
    "extra.micUnsupportedBrowser": "इस ब्राउज़र में माइक्रोफ़ोन रिकॉर्डिंग समर्थित नहीं है",
    "extra.micRequiresHttps": "माइक्रोफ़ोन के लिए localhost या HTTPS आवश्यक है",
    "extra.recordingHint":
      "अधिकतम 60 सेकंड (10 MB)। रोकने पर AutoCore आपकी समीक्षा के लिए पाठ नीचे बॉक्स में रखेगा।",
    "extra.unsupportedBrowserHint":
      "आपका ब्राउज़र ऑडियो रिकॉर्डिंग समर्थित नहीं करता। आप नीचे लिख सकते हैं या Wispr Flow से डिक्टेट कर सकते हैं।",
    "extra.insecureContextHint":
      "ऑडियो रिकॉर्ड करने के लिए AutoCore को localhost या HTTPS पर खोलें। टाइपिंग और Wispr Flow डिक्टेशन अभी भी काम करते हैं।",
    "extra.sttUnavailableHint":
      "स्थानीय वाक् पहचान अभी तैयार नहीं है। नीचे टाइपिंग और Wispr Flow डिक्टेशन सामान्य रूप से काम करते हैं।",
    "extra.micReadyHintPrefix": "अंग्रेज़ी,",
    "extra.micReadyHintSuffix":
      "या हिंग्लिश में निर्देश रिकॉर्ड करने के लिए टैप करें। आपकी समीक्षा और स्वीकृति तक कुछ भी नहीं चलेगा।",
    "extra.micIssue": "माइक्रोफ़ोन समस्या",
    "extra.elapsedTime": "बीता समय {seconds} सेकंड (अधिकतम {max})",
    "extra.recordingStoppedAnnounce": "रिकॉर्डिंग रुक गई। आपका ऑडियो लिखा जा रहा है।",
    "extra.transcriptReviewAnnounce": "आपकी समीक्षा के लिए ट्रांसक्रिप्ट निर्देश बॉक्स में रखा गया।",
    "extra.transcriptChoiceAnnounce":
      "ट्रांसक्रिप्ट तैयार है। चुनें कि इसे मौजूदा लेख में जोड़ना है या बदलना है।",
    "extra.noSpeechAnnounce": "कोई आवाज़ नहीं मिली।",
    "extra.transcriptFallbackMsg":
      "ट्रांसक्रिप्शन उपलब्ध नहीं है। टाइपिंग और Wispr Flow अभी भी काम करते हैं।",
    "extra.transcriptErrorFallback":
      "अभी ऑडियो ट्रांसक्राइब नहीं हो सका। आपका लेख सुरक्षित है।",
    "extra.exampleInsertedAnnounce": "उदाहरण निर्देश डाला गया: {example}",
    "extra.clearedAnnounce": "निर्देश साफ़ किया गया।",
    "extra.replacedAnnounce": "निर्देश को ट्रांसक्रिप्ट से बदला गया।",
    "extra.appendedAnnounce": "ट्रांसक्रिप्ट जोड़ा गया।",
    "extra.understandingAnnounce": "आपके निर्देश को समझा जा रहा है।",
    "extra.freshCommandAnnounce": "नया निर्देश शुरू किया गया।",
    "extra.supportsLanguagesLead": "अंग्रेज़ी,",
    "extra.supportsLanguagesTail":
      "(हिंदी) और हिंग्लिश समर्थित हैं। आप सीधे लिख सकते हैं या Wispr Flow से डिक्टेट कर सकते हैं। नई पंक्ति के लिए Enter दबाएं।",

    // CapabilityNotice
    "extra.systemDetails": "सिस्टम विवरण",
    "extra.technicalModelDetails": "तकनीकी मॉडल विवरण",
    "extra.speechSttLabel": "वाक् पहचान (STT)",
    "extra.llmLabel": "भाषा मॉडल (LLM)",
    "extra.rulesLabel": "अंतर्निहित नियम प्रणाली",
    "extra.defaultTimezoneLabel": "डिफ़ॉल्ट समय क्षेत्र",
    "extra.refreshStatus": "स्थिति ताज़ा करें",
    "extra.available": "उपलब्ध",
    "extra.unavailable": "उपलब्ध नहीं",

    // PlanStatusBanner & ActionPlan
    "extra.reviewYourPlan": "अपनी योजना की समीक्षा करें",
    "extra.startNewCommand": "नया निर्देश शुरू करें",
    "extra.startNewCommandQuestion": "क्या नया निर्देश शुरू करें?",
    "extra.keepCurrentPlan": "मौजूदा योजना रखें",
    "extra.discardAndStartNew": "हटाएं और नया शुरू करें",
    "extra.discardConfirmBody":
      "आपकी वर्तमान योजना में अनिष्पादित कार्य या सहेजा न गया लेख है। नया निर्देश शुरू करने पर यह कार्यक्षेत्र साफ़ हो जाएगा।",
    "extra.actionPlanPreviewAria": "कार्य योजना पूर्वावलोकन",
    "extra.commandOutcomeAria": "निर्देश परिणाम",
    "extra.emptyPlanHint":
      "समीक्षा योग्य योजना बनाने के लिए ऊपर कोई निर्देश सबमिट करें। आपकी स्वीकृति और चलाने तक कुछ भी नहीं चलेगा।",
    "extra.planCancelledTitle": "योजना रद्द की गई",
    "extra.workflowStagesAria": "कार्यप्रवाह चरण",
    "extra.stage1": "1. आपका निर्देश",
    "extra.stage2": "2. योजना समीक्षा",
    "extra.stage3": "3. प्रश्न हल करें",
    "extra.stage4": "4. कार्य स्वीकृत करें",
    "extra.stage5": "5. स्वीकृत कार्य चलाएं",
    "extra.stage6": "6. परिणाम देखें",
    "extra.activeActionsMeta": "v{version} · {count} सक्रिय कार्य · {timezone} · {mode}",
    "extra.modeLlmShort": "स्थानीय AI",
    "extra.modeFallbackShort": "अंतर्निहित नियम",
    "extra.readSummaryAloud": "सारांश बोलकर सुनाएं",
    "extra.stopReadingAloud": "बोलना रोकें",
    "extra.refreshPlan": "योजना ताज़ा करें",
    "extra.planUpdatedTitle": "योजना अपडेट हुई — समीक्षा आवश्यक",
    "extra.connectionInterruptedTitle": "निष्पादन के दौरान कनेक्शन बाधित हुआ",
    "extra.checkLatestStatus": "नवीनतम योजना स्थिति जांचें",
    "extra.couldNotComplete": "अनुरोध पूरा नहीं हो सका",
    "extra.plannedActionsAria": "प्रस्तावित कार्य",
    "extra.removeDialogTitle": "क्या योजना से कार्य हटाएं?",
    "extra.keepAction": "कार्य रखें",
    "extra.removeActionBtn": "कार्य हटाएं",
    "extra.couldNotRemoveAction": "कार्य हटाया नहीं जा सका",
    "extra.removeActionQuestion": "क्या इस योजना से {title} हटाएं?",
    "extra.linkedActionsWarn":
      "जुड़े हुए कार्य ({names}) भी प्रभावित हो सकते हैं या उन्हें पुनः स्वीकृति की आवश्यकता हो सकती है।",

    // PlanChangeSummary
    "extra.planDiffTitle": "योजना अपडेट हुई (संस्करण {from} → {to})",
    "extra.changesApplied": "जुड़े कार्यों में लागू किए गए बदलाव:",
    "extra.addedToPlan": " — योजना में जोड़ा गया",
    "extra.removedFromPlan": " — योजना से हटाया गया",
    "extra.approvalClearedBadge": "स्वीकृति हटाई गई",
    "extra.reapprovalDiffNote":
      "प्रभावित पूर्व-स्वीकृत कार्यों को चलाने से पहले आपकी पुनः स्वीकृति आवश्यक है।",

    // ClarificationPanel
    "extra.clarificationHeader": "स्वीकृति से पहले {count} प्रश्न का उत्तर दें",
    "extra.clarificationBlockedNote":
      "इन विवरणों की पुष्टि होने तक स्वीकृति और निष्पादन रुके रहेंगे।",
    "extra.clarificationQuestionsAria": "स्पष्टीकरण प्रश्न",
    "extra.saveAnswer": "उत्तर सहेजें",
    "extra.typeToEnableSave": "उत्तर सहेजें सक्रिय करने के लिए ऊपर उत्तर लिखें।",
    "extra.cancelActionHint": "यह कार्य नहीं चाहिए? इसे योजना से रद्द करें।",
    "extra.cancelThisAction": "यह कार्य रद्द करें",
    "extra.hintContactLabel": "फ़ोन नंबर या ईमेल पता दर्ज करें",
    "extra.hintContactPlaceholder": "उदा. +919800000101 या name@example.com",
    "extra.hintOffsetLabel": "या पहले के मिनट या स्पष्ट तिथि और समय दर्ज करें",
    "extra.hintOffsetPlaceholder": "उदा. 20 या कल सुबह 9 बजे",
    "extra.hintStartLabel": "या स्पष्ट तिथि और समय दर्ज करें",
    "extra.hintStartPlaceholder": "उदा. कल सुबह 11 बजे या 2026-11-29 10:30 AM",
    "extra.hintDefaultLabel": "या अपना उत्तर लिखें",
    "extra.hintDefaultPlaceholder": "अपना उत्तर दर्ज करें...",

    // ActionCard & ActionEditDialog
    "extra.selectActionAria": "{title} चुनें",
    "extra.updatedPrefix": "अपडेट किया गया:",
    "extra.previousApprovalCleared": "पिछली स्वीकृति हटा दी गई — कृपया समीक्षा करके पुनः स्वीकृत करें।",
    "extra.subjectLabel": "विषय",
    "extra.readFullMessage": "पूरा संदेश पढ़ें",
    "extra.linkedTo": "इससे जुड़ा: {names}",
    "extra.approveBtn": "स्वीकृत करें",
    "extra.removeBtn": "हटाएं",
    "extra.pendingDatetimeToken": "[तिथि व समय — स्पष्टीकरण लंबित]",
    "extra.pendingTimeToken": "[समय — स्पष्टीकरण लंबित]",
    "extra.fieldEvent": "कार्यक्रम",
    "extra.fieldWhen": "समय",
    "extra.fieldDuration": "अवधि",
    "extra.fieldLocation": "स्थान",
    "extra.fieldCalendarExport": "कैलेंडर निर्यात",
    "extra.fieldTask": "कार्य",
    "extra.fieldDue": "नियत समय",
    "extra.fieldTaskToComplete": "पूर्ण करने हेतु कार्य",
    "extra.fieldTaskToUpdate": "अपडेट करने हेतु कार्य",
    "extra.fieldNewTitle": "नया शीर्षक",
    "extra.fieldReminder": "रिमाइंडर",
    "extra.fieldRemindAt": "याद दिलाने का समय",
    "extra.fieldTiming": "अग्रिम समय",
    "extra.fieldRecipient": "प्राप्तकर्ता",
    "extra.minutesUnit": "{minutes} मिनट",
    "extra.minutesBeforeUnit": "{minutes} मिनट पहले",
    "extra.pendingTaskFallback": "लंबित कार्य",
    "extra.editDialogTitle": "संपादित करें: {title}",
    "extra.editDialogWarning":
      "बदलाव सहेजने से योजना संस्करण अपडेट होता है और इस कार्य (तथा जुड़े कार्यों) की पिछली स्वीकृति हट जाती है।",
    "extra.couldNotSaveChanges": "बदलाव सहेजे नहीं जा सके",
    "extra.eventTitleLabel": "कार्यक्रम का शीर्षक",
    "extra.startDateTimeLabel": "प्रारंभ तिथि और समय ({timezone})",
    "extra.durationMinutesLabel": "अवधि (मिनट)",
    "extra.locationOptionalLabel": "स्थान (वैकल्पिक)",
    "extra.notesOptionalLabel": "टिप्पणी (वैकल्पिक)",
    "extra.calendarExportTitleLabel": "कैलेंडर निर्यात शीर्षक",
    "extra.taskTitleLabel": "कार्य शीर्षक",
    "extra.dueDateTimeLabel": "नियत तिथि और समय (वैकल्पिक, {timezone})",
    "extra.descriptionOptionalLabel": "विवरण (वैकल्पिक)",
    "extra.taskNameCompleteLabel": "पूर्ण करने हेतु कार्य नाम",
    "extra.reminderTitleLabel": "रिमाइंडर शीर्षक",
    "extra.minutesBeforeLinkedLabel": "जुड़े कार्यक्रम से पहले मिनट (0–10080)",
    "extra.minutesBeforeHelp": "कार्यक्रम समय से जुड़ा रखने के लिए यह मान सेट रहने दें।",
    "extra.reminderDateTimeLabel": "रिमाइंडर तिथि और समय ({timezone})",
    "extra.recipientNameLabel": "प्राप्तकर्ता का नाम",
    "extra.phoneNumberLabel": "फ़ोन नंबर",
    "extra.whatsappMessageLabel": "WhatsApp संदेश",
    "extra.emailAddressLabel": "ईमेल पता",
    "extra.emailBodyLabel": "ईमेल सामग्री",
    "extra.saveChangesBtn": "बदलाव सहेजें",
    "extra.valEventTitle": "कार्यक्रम का शीर्षक आवश्यक है।",
    "extra.valDuration": "अवधि 5 से 1440 मिनट के बीच होनी चाहिए।",
    "extra.valValidDateTime": "मान्य तिथि और समय दर्ज करें।",
    "extra.valTaskTitle": "कार्य शीर्षक आवश्यक है।",
    "extra.valValidDueDate": "मान्य नियत तिथि और समय दर्ज करें।",
    "extra.valTaskName": "कार्य नाम आवश्यक है।",
    "extra.valReminderTitle": "रिमाइंडर शीर्षक आवश्यक है।",
    "extra.valOffsetEmpty": "जुड़े कार्यक्रम से पहले के मिनट दर्ज करें (0–10080)।",
    "extra.valOffsetRange": "रिमाइंडर अंतराल 0 से 10080 मिनट के बीच होना चाहिए।",
    "extra.valChooseReminderTime": "कृपया रिमाइंडर तिथि और समय चुनें।",
    "extra.valValidReminderTime": "मान्य रिमाइंडर तिथि और समय दर्ज करें।",
    "extra.valWaEmpty": "WhatsApp संदेश खाली नहीं हो सकता।",
    "extra.valPhoneInvalid":
      "मान्य अंतर्राष्ट्रीय नंबर (उदा. +919800000101) या 10-अंकीय भारतीय मोबाइल दर्ज करें।",
    "extra.valEmailSubject": "ईमेल विषय खाली नहीं हो सकता।",
    "extra.valEmailBody": "ईमेल सामग्री खाली नहीं हो सकती।",
    "extra.valEmailAddress": "मान्य ईमेल पता दर्ज करें।",

    // ApprovalPanel & Voice Confirm
    "extra.approvalSectionTitle": "स्वीकृति और निष्पादन",
    "extra.approvalSummaryAria": "योजना स्वीकृति स्थिति सारांश",
    "extra.waitingApprovalCount": "{count} स्वीकृति की प्रतीक्षा में",
    "extra.approvedReadyCount": "{count} स्वीकृत और चलाने के लिए तैयार",
    "extra.questionsRemaining": "{count} प्रश्न शेष",
    "extra.blockedCount": "{count} अवरुद्ध",
    "extra.cancelledCount": "{count} रद्द",
    "extra.clarificationBlocksApproval":
      "पहले ऊपर दिए खुले प्रश्न का उत्तर दें। जब तक सभी प्रश्न हल नहीं होते, स्वीकृति और निष्पादन बंद रहेंगे।",
    "extra.approvalNeverAutoRuns":
      "स्वीकृति देने से ऊपर के विवरण की पुष्टि होती है। स्वीकृति से कुछ भी अपने आप नहीं चलता।",
    "extra.approveAllPending": "सभी लंबित स्वीकृत करें ({count})",
    "extra.approveSelectedCount": "चयनित स्वीकृत करें ({count})",
    "extra.rejectSelectedCount": "चयनित अस्वीकार करें ({count})",
    "extra.rejectPlan": "योजना अस्वीकार करें",
    "extra.readyToRunPrefix": "चलाने के लिए तैयार:",
    "extra.readyToRunSummary": "चलाने पर {count} स्वीकृत कार्य पूरे किए जाएंगे:",
    "extra.runningApproved": "आपके स्वीकृत कार्य चलाए जा रहे हैं...",
    "extra.runSelectedApproved": "चयनित स्वीकृत चलाएं ({count})",
    "extra.runApprovedActions": "स्वीकृत कार्य चलाएं ({count})",
    "extra.cancelApprovedActions": "स्वीकृत कार्य रद्द करें",
    "extra.rejectDialogTitle": "क्या इस योजना के लंबित कार्य अस्वीकार करें?",
    "extra.keepPlan": "योजना रखें",
    "extra.rejectPendingActions": "लंबित कार्य अस्वीकार करें",
    "extra.rejectDialogWarn":
      "इससे इस योजना के सभी अनिष्पादित लंबित या स्वीकृत कार्य रद्द चिह्नित हो जाएंगे। पहले से पूर्ण कार्य पूर्ववत नहीं होंगे।",
    "extra.voiceConfirmBtn": "आवाज़ से पुष्टि करें",
    "extra.voiceConfirmTitle": "आवाज़-निर्देशित पुष्टि",
    "extra.voiceConfirmHelp":
      "इस योजना के लिए अपना निर्णय बोलें या लिखें (उदाहरण: “हाँ, स्वीकृत करो”, “कैलेंडर स्वीकृत करो”, “रद्द करो”, या “चलाओ”)। स्वीकृति से कार्य अपने आप नहीं चलते।",
    "extra.voiceConfirmRecordBtn": "पुष्टि बोलें",
    "extra.voiceConfirmTranscriptLabel": "पहचाना गया पुष्टि पाठ",
    "extra.voiceConfirmTranscriptPlaceholder":
      "ऊपर माइक्रोफ़ोन से बोलें या पुष्टि पाठ लिखें/डिक्टेट करें...",
    "extra.voiceConfirmSubmitBtn": "आवाज़ निर्णय भेजें",
    "extra.voiceConfirmDisambiguate": "कृपया वह विशिष्ट कार्य चुनें जिसका आप उल्लेख कर रहे थे:",

    // ExecutionResults
    "extra.resultsHeading": "परिणाम",
    "extra.actionFailedTitle": "कार्य विफल रहा",
    "extra.actionFailedDefault": "यह कार्य सफल नहीं हो सका।",
    "extra.retryThisAction": "यह कार्य पुनः चलाएं",
    "extra.unknownOutcomeTitle": "परिणाम अनिश्चित — दोबारा चलाने से पहले जांचें",
    "extra.unknownOutcomeBody":
      "यह कार्य समय समाप्त या बाधित हुआ। दोबारा चलाने से पहले अपना स्थानीय कैलेंडर, रिमाइंडर या ड्राफ्ट जांच लें ताकि कुछ दो बार न हो।",
    "extra.blockedByDepTitle": "निर्भरता के कारण अवरुद्ध",
    "extra.blockedByDepDefault": "पिछला चरण पूरा नहीं हुआ।",
    "extra.cancelledTruthNote": "रद्द किया गया — इस चरण के लिए कोई बदलाव नहीं किया गया।",
    "extra.calendarSavedLocal":
      "AutoCore के स्थानीय कैलेंडर में सहेजा गया (Google Calendar या किसी बाहरी क्लिनिक से स्वतः सिंक नहीं होता)।",
    "extra.downloadingIcs": ".ics डाउनलोड हो रहा है…",
    "extra.downloadIcsCalendar": ".ics कैलेंडर फ़ाइल डाउनलोड करें",
    "extra.downloadIcsFile": ".ics फ़ाइल डाउनलोड करें",
    "extra.couldNotDownloadIcs": ".ics फ़ाइल डाउनलोड नहीं हो सकी",
    "extra.icsDownloadFailedDefault": "अभी .ics कैलेंडर फ़ाइल डाउनलोड नहीं हो सकी।",
    "extra.reminderSavedLocal":
      "रिमाइंडर स्थानीय रूप से सहेजा गया। AutoCore खुला होने पर रिमाइंडर अलर्ट करते हैं; ऐप बंद होने पर बैकग्राउंड OS सूचना सुनिश्चित नहीं है।",
    "extra.waPreparedPrefix": "केवल तैयार किया गया — AutoCore ने यह WhatsApp संदेश",
    "extra.waPreparedNot": "नहीं",
    "extra.waPreparedSuffix":
      "भेजा है। WhatsApp खोलें और स्वयं Send दबाएं।",
    "extra.openWhatsApp": "WhatsApp खोलें",
    "extra.copyUnavailableManual":
      "कॉपी उपलब्ध नहीं — कृपया ऊपर दिया संदेश पाठ स्वयं चुनकर कॉपी करें।",
    "extra.emailSavedPrefix": "स्थानीय ड्राफ्ट के रूप में सहेजा गया — AutoCore ने यह ईमेल",
    "extra.emailSavedSuffixShort": "भेजा है। समीक्षा करके भेजने के लिए अपना ईमेल ऐप खोलें।",
    "extra.emailSavedSuffixLong":
      "भेजा है। यह ड्राफ्ट mailto लिंक के लिए बहुत लंबा है; नीचे दिया पाठ अपने ईमेल ऐप में कॉपी करें।",
    "extra.openEmailDraft": "ईमेल ड्राफ्ट खोलें",
    "extra.copyEmailText": "ईमेल पाठ कॉपी करें",
    "extra.revertedBadge": "पूर्ववत किया गया",

    // Guided Mode (7 steps)
    "extra.guidedBannerTitle": "मार्गदर्शित मोड सक्रिय",
    "extra.guidedStepOf": "चरण {step} / 7",
    "extra.guidedStep1": "1. AutoCore को बताएं",
    "extra.guidedStep2": "2. समझा गया जांचें",
    "extra.guidedStep3": "3. स्पष्टीकरण दें",
    "extra.guidedStep4": "4. अंतिम कार्य जांचें",
    "extra.guidedStep5": "5. स्वीकृत/अस्वीकार करें",
    "extra.guidedStep6": "6. चलाएं",
    "extra.guidedStep7": "7. परिणाम",
    "extra.guidedBack": "पीछे",
    "extra.guidedContinue": "आगे बढ़ें",
    "extra.guidedCancel": "रद्द करें",
    "extra.guidedRepeatSpeech": "बोलकर मार्गदर्शन दोहराएं",
    "extra.guidedPlainSummary": "सरल सारांश",
    "extra.guidedStep1Hint":
      "बोलने के लिए माइक्रोफ़ोन बटन टैप करें या नीचे अपना अनुरोध लिखें। आपकी स्वीकृति के बिना कुछ भी नहीं चलता।",
    "extra.guidedStep2Hint":
      "आगे बढ़ने से पहले जांचें कि AutoCore ने आपका अनुरोध सही समझा है या नहीं।",
    "extra.guidedStep3Hint":
      "कृपया नीचे दिए प्रश्नों का उत्तर दें ताकि AutoCore के पास सटीक विवरण हो।",
    "extra.guidedStep4Hint":
      "प्रत्येक प्रस्तावित कार्य की समीक्षा करें। आप विवरण बदल सकते हैं या किसी कार्य को हटा सकते हैं।",
    "extra.guidedStep5Hint":
      "इन कार्यों को अनुमति देने के लिए स्वीकृत करें चुनें, या रद्द करने के लिए अस्वीकार करें। स्वीकृति से अभी कुछ नहीं चलता।",
    "extra.guidedStep6Hint":
      "आपके कार्य स्वीकृत हो चुके हैं। तैयार होने पर स्वीकृत कार्य चलाएं दबाएं।",
    "extra.guidedStep7Hint":
      "नीचे परिणाम देखें। पात्र स्थानीय कार्यों को सुरक्षित रूप से पूर्ववत किया जा सकता है।",

    // Briefing / Templates / Onboarding / Retrieval extras
    "extra.dailyBriefingBtn": "दैनिक दिनचर्या",
    "extra.welcomeGuideBtn": "स्वागत मार्गदर्शिका",
    "extra.briefingLoading": "दैनिक दिनचर्या लोड हो रही है...",
    "extra.openCalendar": "कैलेंडर खोलें",
    "extra.openTasks": "कार्य खोलें",
    "extra.openReminders": "रिमाइंडर खोलें",
    "extra.openHistory": "इतिहास खोलें",
    "extra.templateIntervalUnit": "दिन / सप्ताह",
    "extra.onboardingMicTitle": "वॉइस माइक्रोफ़ोन बनाम Wispr Flow",
    "extra.onboardingMicDesc":
      "अंतर्निहित वाक् पहचान के लिए बोलना शुरू करें दबाएं, या Wispr Flow से सीधे टेक्स्ट बॉक्स में डिक्टेट करें।",
    "extra.onboardingClarifyTitle": "स्पष्टीकरण और सुधार",
    "extra.onboardingClarifyDesc":
      "यदि समय या संपर्क अस्पष्ट हो, तो AutoCore पहले आपसे पूछता है। आप स्वीकृति से पहले “10 नहीं, 11 बजे” जैसे सुधार भी लिख सकते हैं।",
    "extra.onboardingApprovalTitle": "अलग स्वीकृति और निष्पादन",
    "extra.onboardingApprovalDesc":
      "स्वीकृति केवल विवरण की पुष्टि करती है—जब तक आप स्वीकृत कार्य चलाएं न दबाएं, कुछ नहीं चलता। काल्पनिक उदाहरण: “शुक्रवार शाम 4 बजे डेंटल चेकअप जोड़ें”।",
    "extra.onboardingDraftsTitle": "स्थानीय ड्राफ्ट और सीमित पूर्ववत",
    "extra.onboardingDraftsDesc":
      "WhatsApp, ईमेल और .ics फ़ाइलें स्थानीय रूप से तैयार होती हैं और कभी स्वतः नहीं भेजी जातीं। स्थानीय कार्यों, कार्यक्रमों और रिमाइंडरों में पूर्ववत (Undo) उपलब्ध है।",
    "extra.onboardingA11yTitle": "भाषा, मार्गदर्शित मोड और अक्षर आकार",
    "extra.onboardingA11yDesc":
      "कभी भी English और हिंदी के बीच बदलें, बड़े 44px+ बटन के लिए मार्गदर्शित मोड चालू करें, या बोलकर सारांश सुनें।",
  },
} as const;

export type ExtraHomeKey = keyof typeof EXTRA_HOME_COPY.en;

function formatExtra(
  locale: UiLocale,
  key: ExtraHomeKey,
  params?: Record<string, string | number>,
): string {
  const table = EXTRA_HOME_COPY[locale] ?? EXTRA_HOME_COPY.en;
  const raw = table[key] ?? EXTRA_HOME_COPY.en[key] ?? key;
  if (!params) return raw;
  return raw.replace(/\{([a-zA-Z0-9_]+)\}/g, (full, token: string) => {
    if (Object.prototype.hasOwnProperty.call(params, token)) {
      return String(params[token]);
    }
    return full;
  });
}

export function useHomeText() {
  const acc = useAccessibility();
  const tx = useCallback(
    (key: ExtraHomeKey, params?: Record<string, string | number>) =>
      formatExtra(acc.uiLanguage, key, params),
    [acc.uiLanguage],
  );
  return { ...acc, tx };
}
