"""The demo console's API (mock data), under /api/demo. For developers only; the product API is services/api/routes.

    /api/demo/clients, /api/demo/jobs ...   one synthetic client and job (services/api/mock.py); steps 6 to 8 run for real
                                            on the synthetic sample (services/orchestrator/real_steps.py), step 7's
                                            questions can be answered
    /api/demo/jobs/{id}/uploads             save a file for the demo job
    /api/demo/recipes, /api/demo/jobs/{id}/files/{file}/...   steps 4 and 5 on one file, with saved or pasted recipes

The console pages that use them are under /dev (apps/web/src/dev/). The Pipeline page (/dev/pipeline,
services/api/routes/pipeline.py) runs steps 4 to Prepare on real readers and is the main way to check the flow.
"""

from fastapi import APIRouter

from services.api.demo import clients, jobs, readers, uploads

router = APIRouter()
for module in (clients, jobs, uploads, readers):
    router.include_router(module.router)
