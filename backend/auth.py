
import os
import jwt

from jwt import PyJWKClient

from jwt.exceptions import (
    InvalidTokenError,
    PyJWKClientError,
    PyJWKClientConnectionError,
)

from fastapi import Depends, HTTPException, status

from fastapi.security import (
    HTTPBearer,
    HTTPAuthorizationCredentials,
)


AWS_REGION = os.getenv(
    "AWS_REGION", ""
).strip()

USER_POOL_ID = os.getenv(
    "COGNITO_USER_POOL_ID", ""
).strip()

CLIENT_ID = os.getenv(
    "COGNITO_CLIENT_ID", ""
).strip()


if not AWS_REGION or not USER_POOL_ID or not CLIENT_ID:
    raise RuntimeError(
        "Amazon Cognito configuration is missing."
    )


ISSUER = (
    f"https://cognito-idp.{AWS_REGION}.amazonaws.com/"
    f"{USER_POOL_ID}"
)

JWKS_URL = f"{ISSUER}/.well-known/jwks.json"

jwks_client = PyJWKClient(
    JWKS_URL,
    cache_jwk_set=True,
    timeout=5,
)

bearer_scheme = HTTPBearer(auto_error=False)


def unauthorized():
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication token.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_user(
    credentials: HTTPAuthorizationCredentials = Depends(
        bearer_scheme
    ),
) -> str:

    if credentials is None:
        raise unauthorized()

    try:
        token = credentials.credentials

        signing_key = (
            jwks_client.get_signing_key_from_jwt(token)
        )

        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=ISSUER,
            options={
                "verify_aud": False,
                "require": [
                    "exp",
                    "iat",
                    "iss",
                    "sub",
                    "client_id",
                    "token_use",
                ],
            },
        )

        if claims.get("token_use") != "access":
            raise unauthorized()

        if claims.get("client_id") != CLIENT_ID:
            raise unauthorized()

        user_sub = claims.get("sub")

        if not isinstance(user_sub, str) or not user_sub:
            raise unauthorized()

        return user_sub

    except PyJWKClientConnectionError:
        raise HTTPException(
            status_code=503,
            detail="Authentication service unavailable.",
        ) from None

    except (InvalidTokenError, PyJWKClientError):
        raise unauthorized() from None
