from setuptools import setup, find_packages

setup(
    name='Companion',
    version='0.1.0',
    packages=find_packages(where='src'),
    package_dir={'': 'src'},
    description='Deep Agents AI Companion',
    author='Blake Martin',
    python_requires='>=3.12',
    install_requires=[
        # Dependencies are managed in requirements.txt
    ],
)