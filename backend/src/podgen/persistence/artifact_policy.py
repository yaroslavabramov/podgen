"""Visibility and scope of persisted artifacts."""

CONFIG_KINDS = {
    "PolicyBundle",
    "Policy",
    "PromptDefinition",
    "ToolsetDefinition",
    "ModelProfile",
    "ProcessingProfile",
    "VoiceProfile",
    "PronunciationLexicon",
}
HIDDEN_KINDS = {"EvaluationCase", "EvaluationAnnotation", "EvaluationResult", "HumanAssessment"}
