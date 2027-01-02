# Can a third-party ordered pack run twice?

For [Nick’s request in #8](https://github.com/nkieswetter/ashen-engine/issues/8#issuecomment-8258741849). Original fixture and notes by Mauricio Longo with AI assistance from Tony, Greisson. Offered under [Apache-2.0](../../Ashen%20Core/LICENSE.txt). No engine edits, external assets, GL mocks or dependencies beyond the existing rc6 environment. Run separately from release verification.

Core already checks setup/draw failures and the orientation and averaging of samples. This adds two cases through `ordered_v1.render`:

1. Render pack A, then a second instance with a different marker, then a fresh A with the job order reversed. Check binding, preparation and stage order, one release per registered resource on normal return, and every decoded RGB pixel against an independent expected pattern. A 3 × 2 corner marker tests the stage overlay and sample mean. Compare the two A runs in frame order.
2. Raise inside `bind` just after registering a GL buffer. Confirm propagation, release exactly once, no later stage or PNG, and a successful independent pack on the same renderer.

With `$py` set to an existing Core Python, run from the fixture folder in PowerShell:

```powershell
& $py -I -B .\test_ordered_pack.py
```

That tests the **installed** engine. To test an explicit trusted development checkout, set `$src` to its `Ashen Core/src` directory and use:

```powershell
& $py -I -B -c 'import runpy,sys,pathlib; p=pathlib.Path(sys.argv.pop(1)).resolve(); sys.path.insert(0,str(p)); import ashen_core as a; assert pathlib.Path(a.__file__).resolve().parent==p/"ashen_core"; sys.argv.pop(0); runpy.run_path(sys.argv[0],run_name="__main__")' $src .\test_ordered_pack.py
```

### Local results · 2 January 2027

Both cases passed separately on installed 0.1.0rc6, upstream `5a0eb6f`, parallel PNG saving `44f9fc4` and GPU frame delivery `5f6310f`. No opt-in flags or combined branches. Core’s existing three ordered tests also passed against the installed package. Windows 11 build 26300, RTX 4060 Laptop, GL 3.3 NVIDIA 621.14, Python 3.14.11, ModernGL 5.13.0, glcontext 3.1.0, Pillow 13.0.0, NumPy 2.5.4, SciPy 1.18.1. No Linux, Mac, second GPU or performance claim. This checks observed release calls, not the driver’s memory usage. It assumes ordered job execution, not ordered file visibility.
