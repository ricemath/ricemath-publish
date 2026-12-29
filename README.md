# ricemath-publish

This repository uploads the packages of the [RiceMath](https://ricemath.com) libraries to package registries.
It holds only upload instructions. No key, password or token is in its files.

- NuGet: `.github/workflows/nuget.yml`, started by hand, with Trusted Publishing.
- Maven Central: `.github/workflows/maven.yml`, started by hand. It checks the package, signs it and uploads it. The upload waits until
  the owner publishes it in the portal. The access token and the signing key are secrets of the environment `maven-central`.
