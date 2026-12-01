# Every API reply has the same JSON shape, so the frontend always knows where to look.
# Classes = the SHAPE of the body (which fields, their types). Pydantic validates it and docs show it.
# Functions = the SENDING (wrap data in the shape, pick the status code, return a JSONResponse).
# Why split: routes just call success_response(data), they never build the dict or repeat the shape.

from typing import Any

from fastapi import status
from fastapi.responses import JSONResponse
from pydantic import BaseModel , Field

class SuccessResponse[T](BaseModel):
    sucess:bool = True
    message:str
    data:T | None = None
    
class ErrorResponse[T](BaseModel):
    success:bool = False
    message:str
    error:T | None = None
    
def succcess_response(data:Any=None,message:str="Success",status_code:int=status.HTTP_200_OK)->JSONResponse:
    body = SuccessResponse[Any](message=message,data=data)
    return JSONResponse(status_code=status_code,content=body.model_dump(mode="json"))

def error_response(status_code:int, code:str,message:str, details:dict[str,Any],headers:dict[str,str]):
    body=ErrorResponse(message=message,code = code,details = details or {})
    return JSONResponse(status_code=status_code,content=body.model_dump(mode="json"),headers=headers)