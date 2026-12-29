from azure.ai.vision.imageanalysis import ImageAnalysisClient
from azure.ai.vision.imageanalysis.models import VisualFeatures
from azure.core.credentials import AzureKeyCredential
from nova.integrations.azure_ai.credentials import resolve_credentials
from nova.observability.logger import get_logger

logger = get_logger(__name__)


def analyze_image(image_data: bytes, credentials: dict = None):
    endpoint, key = resolve_credentials(
        credentials, "AZURE_VISION_ENDPOINT", "AZURE_VISION_API_KEY"
    )

    if not endpoint or not key:
        logger.error("Azure Vision credentials missing")
        raise ValueError("Azure Vision credentials are not configured. Please add them in your profile.")

    client = ImageAnalysisClient(endpoint=endpoint, credential=AzureKeyCredential(key))

    try:
        result = client.analyze(
            image_data=image_data,
            visual_features=[
                VisualFeatures.CAPTION,
                VisualFeatures.READ,
                VisualFeatures.TAGS,
                VisualFeatures.OBJECTS
            ]
        )
        return result
    except Exception as e:
        logger.error(f"Error in Vision service: {e}", exc_info=True)
        raise e
