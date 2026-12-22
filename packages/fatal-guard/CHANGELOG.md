# Changelog

## [0.3.5](https://github.com/Ikalus1988/MisakaNet/compare/fatal-guard-v0.3.4...fatal-guard-v0.3.5) (2026-12-22)


### Bug Fixes

* **deps:** drop the vulnerable orjson and transformers from uv.lock ([#6879](https://github.com/Ikalus1988/MisakaNet/issues/6879)) ([fd07f1e](https://github.com/Ikalus1988/MisakaNet/commit/fd07f1e254a082533dd3c31b92eff549213b054d))

## [0.3.4](https://github.com/Ikalus1988/MisakaNet/compare/fatal-guard-v0.3.3...fatal-guard-v0.3.4) (2026-12-18)


### Bug Fixes

* **fatal-guard:** block Windows cmd payload injection and close redaction gaps ([#6815](https://github.com/Ikalus1988/MisakaNet/issues/6815)) ([a21399f](https://github.com/Ikalus1988/MisakaNet/commit/a21399f29f28f87d8ebce951010facc8a365733c))
* **fatal-guard:** bound redaction regexes and redact bare Bearer tokens ([#6820](https://github.com/Ikalus1988/MisakaNet/issues/6820)) ([36beb1d](https://github.com/Ikalus1988/MisakaNet/commit/36beb1d008e295ee424cdf2e91dc9582315dae0c))
* **fatal-guard:** close redaction and ComSpec injection gaps ([#6810](https://github.com/Ikalus1988/MisakaNet/issues/6810)) ([0e1ae41](https://github.com/Ikalus1988/MisakaNet/commit/0e1ae413bcccc8d5f4c5872a88e2e6e949e89ad0))

## [0.3.3](https://github.com/Ikalus1988/MisakaNet/compare/fatal-guard-v0.3.2...fatal-guard-v0.3.3) (2026-11-14)


### Documentation

* **readme:** the language switcher offers the fourth language ([#4752](https://github.com/Ikalus1988/MisakaNet/issues/4752)) ([35addda](https://github.com/Ikalus1988/MisakaNet/commit/35addda33b68ca84e411c2e340d3068e7fa777c6))

## [0.3.2](https://github.com/Ikalus1988/MisakaNet/compare/fatal-guard-v0.3.1...fatal-guard-v0.3.2) (2026-10-29)


### Bug Fixes

* **fatal-guard:** publish the files the package requires ([#4028](https://github.com/Ikalus1988/MisakaNet/issues/4028)) ([c094a22](https://github.com/Ikalus1988/MisakaNet/commit/c094a22676ad040a36ced19b8792e53132445db9))

## [0.3.1](https://github.com/Ikalus1988/MisakaNet/compare/fatal-guard-v0.3.0...fatal-guard-v0.3.1) (2026-10-29)


### Bug Fixes

* **fatal-guard:** one payload contract on every platform, and a program path with spaces ([#3672](https://github.com/Ikalus1988/MisakaNet/issues/3672)) ([5117412](https://github.com/Ikalus1988/MisakaNet/commit/5117412918b4f3b45a2234fb0d8be485bddd8a0a))
* **fatal-guard:** the crash payload carries the error text, not the exit code ([#3647](https://github.com/Ikalus1988/MisakaNet/issues/3647)) ([86bdc3e](https://github.com/Ikalus1988/MisakaNet/commit/86bdc3e48fa1e2e46934db434ccaad1ad1a7dbcf))
* **fatal-guard:** the version test pinned the version it was testing ([#4014](https://github.com/Ikalus1988/MisakaNet/issues/4014)) ([48f488d](https://github.com/Ikalus1988/MisakaNet/commit/48f488db18b1bd159deff5e9c194901247c7f389))


### Tests

* **fatal-guard:** the Windows tokenizer test asserted a token count the machine decides ([#3678](https://github.com/Ikalus1988/MisakaNet/issues/3678)) ([40dbc21](https://github.com/Ikalus1988/MisakaNet/commit/40dbc216152f6186f6a61a7bf5433f9b0a25ffa1))
