"""
CDK Stack for S3 + CloudFront static website hosting.

Creates:
  - S3 bucket (private, no public access)
  - CloudFront distribution with OAC
  - Automatic deployment of frontend assets
"""

import os

from aws_cdk import (
    CfnOutput,
    RemovalPolicy,
    Stack,
    aws_cloudfront as cloudfront,
    aws_cloudfront_origins as origins,
    aws_s3 as s3,
    aws_s3_deployment as s3deploy,
)
from constructs import Construct

_DIR = os.path.dirname(os.path.abspath(__file__))


class WebsiteStack(Stack):
    def __init__(self, scope: Construct, id: str, **kwargs):
        super().__init__(scope, id, **kwargs)

        # S3 bucket — private, CloudFront serves content via OAC
        site_bucket = s3.Bucket(
            self, "SiteBucket",
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
        )

        # CloudFront distribution
        distribution = cloudfront.Distribution(
            self, "SiteDistribution",
            default_behavior=cloudfront.BehaviorOptions(
                origin=origins.S3BucketOrigin.with_origin_access_control(site_bucket),
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                cache_policy=cloudfront.CachePolicy.CACHING_OPTIMIZED,
            ),
            default_root_object="index.html",
            error_responses=[
                cloudfront.ErrorResponse(
                    http_status=403,
                    response_http_status=200,
                    response_page_path="/index.html",
                ),
                cloudfront.ErrorResponse(
                    http_status=404,
                    response_http_status=200,
                    response_page_path="/index.html",
                ),
            ],
        )

        # Deploy frontend files and docs to S3 and invalidate CloudFront cache
        s3deploy.BucketDeployment(
            self, "DeploySite",
            sources=[
                s3deploy.Source.asset(os.path.join(_DIR, "..", "frontend")),
            ],
            destination_bucket=site_bucket,
            distribution=distribution,
            distribution_paths=["/*"],
        )
        s3deploy.BucketDeployment(
            self, "DeployDocs",
            sources=[
                s3deploy.Source.asset(os.path.join(_DIR, "..", "docs")),
            ],
            destination_bucket=site_bucket,
            destination_key_prefix="docs",
            distribution=distribution,
            distribution_paths=["/docs/*"],
            prune=False,
        )

        # Outputs
        CfnOutput(self, "WebsiteURL",
            value=f"https://{distribution.distribution_domain_name}",
            description="CloudFront URL for Smart Real Estate Search",
        )
        CfnOutput(self, "DistributionId",
            value=distribution.distribution_id,
            description="CloudFront Distribution ID",
        )
        CfnOutput(self, "BucketName",
            value=site_bucket.bucket_name,
            description="S3 Bucket for website assets",
        )
