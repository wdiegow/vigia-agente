from google import genai #trae la libreria genai que me permite usar gemini desde pythhon
from dotenv import load_dotenv  #solo trae la funcion load_dotenv 

load_dotenv() #lee mi apikey del .env y me permite usarla en el codigo
cliente = genai.Client() #crea el objeto que se comnunica con gemini

respuesta = cliente.models.generate_content(
    model = "gemini-3.5-flash-lite",
    contents = "Explicame en una frase que es un agente de IA",
)

print(respuesta.text)