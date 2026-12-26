from io import BytesIO
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
import json
from gym.models import GymBankAccount
from gym.payouts import cipher

CARD="6037997512345670"
IBAN="IR062960000000100324200001"

def receipt(color=(150,100,30)):
    b=BytesIO();Image.new("RGB",(32,32),color).save(b,format="PNG")
    return SimpleUploadedFile("synthetic.png",b.getvalue(),content_type="image/png")

def set_bank(gym):
    return GymBankAccount.objects.update_or_create(gym=gym,defaults={"encrypted_details":cipher(gym.pk).encrypt(json.dumps({"card":CARD,"iban":IBAN}).encode())})
