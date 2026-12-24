# Changelog

## 0.1.0 (2026-12-24)


### Features

* accept the version next to a pin and check it against its tag (WP-007) ([6add10a](https://github.com/Bastianciito/myjcard-ci/commit/6add10aa50d4c2f29bc241a653718591fad8ca46))
* accept the version of a hook without a v (WP-007) ([3f4a380](https://github.com/Bastianciito/myjcard-ci/commit/3f4a38095d8563460a7c81de1b36628d12f5bb36))
* add the shared no-comments gate (WP-007) ([499fc27](https://github.com/Bastianciito/myjcard-ci/commit/499fc27eb784c8a2f275503ac2b648cda5ea7ffa))
* allow only listed triggers, runners and shells in workflows (WP-007) ([03fdb84](https://github.com/Bastianciito/myjcard-ci/commit/03fdb847f04242c20e07f282b3b8e119fc299776))
* build the database of the api gate until it is published (WP-007) ([ae1679d](https://github.com/Bastianciito/myjcard-ci/commit/ae1679d94f64b84bd27421b19e51979e4c6417cf))
* build, scan, sign and publish images by digest (WP-007) ([e2c866d](https://github.com/Bastianciito/myjcard-ci/commit/e2c866d88b5e8ff7c447928c8209329cead2b334))
* enforce the workflow policy with a static check (WP-007) ([b62c75e](https://github.com/Bastianciito/myjcard-ci/commit/b62c75e143297f226c27718ffdf4a64a109320ce))
* hold images from outside Docker Hub until they are 7 days old (WP-007) ([6093b2c](https://github.com/Bastianciito/myjcard-ci/commit/6093b2c3474f89b7fca16bb52b511ca85a5d9aa9))
* install ci tools pinned by hash (WP-007) ([0221bce](https://github.com/Bastianciito/myjcard-ci/commit/0221bced0da5d51eea58f634253b977768aecde3))
* keep scanner settings and exceptions in this repository (WP-007) ([fd0ae9f](https://github.com/Bastianciito/myjcard-ci/commit/fd0ae9f939d9adb6c7e53e0041b7c248bfe8656e))
* propose the patch of a vulnerable published image (WP-007) ([608a834](https://github.com/Bastianciito/myjcard-ci/commit/608a8340ac911e7c3b80616e5916d512f7856ece))
* propose the updates of the pinned tools every week (WP-007) ([06965f7](https://github.com/Bastianciito/myjcard-ci/commit/06965f7af9309ba8a0839f2efcdd01c6ef2e6ed1))
* publish versions of this repository (WP-007) ([712826e](https://github.com/Bastianciito/myjcard-ci/commit/712826ea3ce2caa2a269b4e5ecc0fafe5d6c55d3))
* refuse private files in public repositories (WP-007) ([42b741d](https://github.com/Bastianciito/myjcard-ci/commit/42b741dbba2dee5c6407dea1fd28d6ff2fb920f4))
* replace Renovate with a checked Dependabot policy (WP-007) ([78d56ef](https://github.com/Bastianciito/myjcard-ci/commit/78d56ef690aeabab0e83738c65be3a778599e25b))
* share an update policy and update the pinned tools with it (WP-007) ([bd11844](https://github.com/Bastianciito/myjcard-ci/commit/bd118441e42d823f96daa325abe5804316e9564a))
* shared gates and signed image workflows (WP-007) ([abb4460](https://github.com/Bastianciito/myjcard-ci/commit/abb44605115300ad84be7b9f004a0b98c5bf2851))
* verify every layer, the sbom and the commit before publishing (WP-007) ([ffe32fd](https://github.com/Bastianciito/myjcard-ci/commit/ffe32fd1cc1ea9421d6b896b282d006d01ba90ba))
* versions, weekly patches and updates (WP-007) ([ae0633c](https://github.com/Bastianciito/myjcard-ci/commit/ae0633c84b91811e63d90910779d14781560c330))


### Bug Fixes

* check hostile files in bounded time (WP-007) ([837d983](https://github.com/Bastianciito/myjcard-ci/commit/837d98336cb9bfee7021724d90c457ab717b761c))
* **gates:** fail on images that cannot be dated and on ecosystems without updates (WP-007) ([6d344b4](https://github.com/Bastianciito/myjcard-ci/commit/6d344b4cd98f215775dc5d3e303f3d7cb51e5eb3))
* **gates:** read Dockerfile.&lt;known type&gt; as that type (WP-007) ([845d96d](https://github.com/Bastianciito/myjcard-ci/commit/845d96d59c84004d15d866e3347acec8e84d1cc9))
* ignore case in the input names of actions (WP-007) ([ed804a9](https://github.com/Bastianciito/myjcard-ci/commit/ed804a9b6841cb6151bb5301a18d2caf94ac9b1a))
* name the package of each fixed vulnerability and read heredocs exactly (WP-007) ([fb467b4](https://github.com/Bastianciito/myjcard-ci/commit/fb467b464e32366058ef22b821173baf805d6e95))
* propose the weekly patch only when it fixes the image (WP-007) ([59f0f17](https://github.com/Bastianciito/myjcard-ci/commit/59f0f17e22ab581be60f9d64cf22b36eb84e89db))
* publish only the exact files of the scan and refuse ambiguous manifests (WP-007) ([99ba36a](https://github.com/Bastianciito/myjcard-ci/commit/99ba36ab514ae6c205eff24a4a27ea0eb5be4af6))
* read pragma pairs, yaml continuations and bash patterns correctly (WP-007) ([b49c7fa](https://github.com/Bastianciito/myjcard-ci/commit/b49c7fa6c60541cf727d25864ccdd2b184f52949))
* recognise an unquoted environment dump in a nested shell (WP-007) ([02c3588](https://github.com/Bastianciito/myjcard-ci/commit/02c35884dbdd9db4d8b35e67aebd3b3faae49cf4))
* refuse YAML aliases in workflows (WP-007) ([694c534](https://github.com/Bastianciito/myjcard-ci/commit/694c534a47c9212e5573ce07ce6de8b05cdb9f09))
* tell a missing image from an unreachable registry (WP-007) ([91fb823](https://github.com/Bastianciito/myjcard-ci/commit/91fb8237e9102603beab9473aff594b7540835b4))
* **tools:** keep proposing when one lookup fails (WP-007) ([996c77a](https://github.com/Bastianciito/myjcard-ci/commit/996c77a37330f206787d4e7139759b7b9410eab1))
* verify the media type and the unpacked layers of an image (WP-007) ([907112f](https://github.com/Bastianciito/myjcard-ci/commit/907112fccc910aa42dde8534567397c445372010))
